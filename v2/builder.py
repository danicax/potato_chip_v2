"""Checked, static reaction profiles and ordinary lane assembly for Potato Chip V2."""
from dataclasses import dataclass
from typing import Optional, Tuple
from arch.latency import fused
from chip import asm

VARIANTS = ("fused", "lean", "mirror", "extended")


def bounded(x, limit, what):
    if type(x) is not int or not 0 <= x <= limit:
        raise ValueError(f"{what} must be an integer in 0..{limit}")
    return x


@dataclass(frozen=True)
class Action:
    mask: int = 255
    xor: int = 0
    add: bool = False
    update: bool = False
    lookup: bool = False

    def encode(self):
        if not all(type(x) is bool for x in (self.add, self.update, self.lookup)):
            raise ValueError("action flags must be booleans")
        if self.lookup and (self.add or self.xor or self.mask != 255):
            raise ValueError("a table read cannot also transform its input")
        return ((bounded(self.mask,255,"mask") << 8) | bounded(self.xor,255,"xor"),
                self.add | (self.update << 1) | (self.lookup << 2))


@dataclass(frozen=True)
class Rules:
    # (mask, expected). A route miss goes to the waiting firmware handler.
    route: Tuple[int,int] = (0, 0)
    choose: Tuple[int,int] = (0, 0)
    otherwise: Action = Action()
    matched: Action = Action()

    def encode(self):
        def pair(p):
            mask, match = p
            bounded(mask,255,"predicate mask")
            bounded(match,255,"predicate value")
            if match & ~mask:
                raise ValueError("impossible predicate")
            return mask << 8 | match
        lo, a = self.otherwise.encode()
        hi, b = self.matched.encode()
        return (pair(self.route) | pair(self.choose) << 16 | lo << 32 |
                hi << 48 | (64 | a | b << 3) << 64)


@dataclass(frozen=True)
class Frame:
    pins: Tuple[int,int,int,int] = (0,1,2,3)  # data, clock, select, reply
    rx_bits: int = 8
    tx_bits: int = 8
    falling: bool = False
    lsb: bool = False
    select_high: bool = False
    open_drain: bool = False
    glitch_filter: bool = False
    timeout: int = 96

    def encode(self):
        if len(self.pins) != 4 or len(set(self.pins)) != 4:
            raise ValueError("four distinct pin owners required")
        word = sum(bounded(p, 6, "pin") << (3*i) for i,p in enumerate(self.pins))
        for n, limit, pos in ((self.rx_bits, 16, 12), (self.tx_bits, 8, 16)):
            if not bounded(n, limit, "frame length"):
                raise ValueError("empty frame")
            word |= (n-1) << pos
        for i,flag in enumerate((self.falling,self.lsb,self.select_high,self.open_drain,self.glitch_filter)):
            if type(flag) is not bool:
                raise ValueError("frame flags must be boolean")
            word |= flag << (19+i)
        if not bounded(self.timeout,255,"timeout"):
            raise ValueError("timeout must be nonzero")
        return word


@dataclass(frozen=True)
class Program:
    image: bytes
    frame: Frame
    variant: str
    lanes: int
    earliest_capture: int
    worst_clocks: int
    code_words: int
    data_words: int

    def report(self):
        return dict(variant=self.variant, lanes=self.lanes, code_words=self.code_words,
                    data_words=self.data_words, load_bytes=len(self.image),
                    fast_host_load_clocks=len(self.image)+2, worst_clocks=self.worst_clocks,
                    earliest_capture=self.earliest_capture, setup=self.earliest_capture-self.worst_clocks)


def legacy(pins, programs, idle=None, groups=3):
    """Assemble ordinary lane source without requesting a reaction unit."""
    if groups not in (1,2,3) or not 1 <= len(programs) <= groups or len(pins) > 7:
        raise ValueError("legacy image does not fit")
    if len(set(pins)) != len(pins):
        raise ValueError("duplicate pin")
    for p in programs:
        if isinstance(p,tuple) and p[1] not in (1,2,4):
            raise ValueError("lane count")
    return asm.image(pins, programs, idle)


def compile_profile(frame=Frame(), rules=None, fallback="echo", table=None,
                    lanes=4, earliest_capture=4, variant="extended"):
    """Compile one immutable image. Bounds apply to these waiting handlers only.

    The caller supplies the earliest *permitted* capture for the entire profile.
    The actual gap is never sent to the chip. Load with CS idle. Allow 12 clocks
    before starting a frame, and one complete idle interval between frames.
    """
    if variant not in VARIANTS or type(lanes) is not int or lanes not in (1,2,4):
        raise ValueError("unsupported architecture or lane count")
    framing = frame.encode()
    if variant != "extended" and framing != Frame().encode():
        raise ValueError("programmable framing needs extended")
    if rules is not None and variant == "fused":
        raise ValueError("fused has no local rules")
    if fallback not in ("echo","xor","state","register","lookup"):
        raise ValueError("unbounded firmware handler")
    rule_word = rules.encode() if rules is not None else 0
    use_table = rules is not None and (rules.matched.lookup or rules.otherwise.lookup)
    if use_table and variant == "lean":
        raise ValueError("lean has no mirror")
    if table is None:
        if use_table or fallback == "lookup":
            raise ValueError("missing initial data")
        table = ()
    elif len(table) != 16:
        raise ValueError("supply exactly 16 table bytes")
    init = [bounded(x,255,"table byte") for x in table]
    base = 3 + 2*int(frame.glitch_filter)
    wc = base
    if rules is None or rules.route[0]:
        # A waiting lane can miss its turn by lanes-1 clocks. A branch
        # consumes another turn, as does a synchronous data-memory access.
        cost = {"lookup":max(2,lanes), "register":lanes}.get(fallback,0)
        wc += lanes-1 + cost
    bounded(earliest_capture,base+256,"earliest_capture")
    if earliest_capture <= wc:
        raise ValueError(f"needs at least {wc+1} clocks including setup")
    if frame.timeout <= earliest_capture:
        raise ValueError("inactivity timeout is shorter than the turnaround")
    slack = earliest_capture - base - 1
    profile = framing | slack << 24 | rule_word << 32 | frame.timeout << 120
    # Exactly four words in section 30. The same image loader writes both
    # the SRAM and the mirrored low bytes, before execution is possible.
    image = bytearray([0x20,0,1,0,0,lanes-1, 0x30,0,4])
    image += profile.to_bytes(16,"little")
    words = fused.words(fallback)
    if init:
        image += bytes([0,248,8])
        for i in range(14,-1,-2):
            image += bytes([init[i],0,init[i+1],0])
    image += bytes([0,0,len(words)])
    image += b"".join(w.to_bytes(4,"little") for w in words)
    return Program(bytes(image),frame,variant,lanes,earliest_capture,wc,len(words),len(init))


def example(job, variant="extended", lanes=4, earliest_capture=None, frame=Frame()):
    """Named examples are Python programs. No protocol identifiers enter the RTL."""
    a = Action
    xor = a(xor=0xa5)
    rules = {"echo": Rules(), "xor": Rules(matched=xor),
             "state": Rules(matched=a(add=True, update=True)),
             "register": Rules(choose=(128,128), otherwise=a(add=True), matched=a(mask=127,update=True)),
             "lookup": Rules(matched=a(lookup=True)),
             "mixed": Rules(route=(128,0),matched=xor)}[job]
    if variant == "fused" or (job == "lookup" and variant == "lean"):
        if job == "mixed":
            raise ValueError("mixed needs hardware classification")
        rules = None
    fallback = "lookup" if job=="mixed" else job
    data = [(i*73+41)&255 for i in range(16)] if fallback=="lookup" else None
    if earliest_capture is None:
        earliest_capture = 4 + 2*int(frame.glitch_filter) if rules and job!="mixed" else 16
    return compile_profile(frame, rules, fallback, data, lanes, earliest_capture, variant)
