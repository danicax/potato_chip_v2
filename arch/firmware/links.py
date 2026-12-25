"""Programs for the practice protocols of evals/aliens, on the three-memory chip. One lane in each group:

    O sends: prefix, payload, check and suffix, with stuffing and line code, on exact clocks
    R receives: samples, takes out the line code and the stuffed bits. While the chip sends, it drives the second wire
    C compares the check, holds the conversation, works out the answer, and tells the host

`program(p)` takes the parsed description and returns three programs for `Lanes.load` or `chip.asm.image`. This is our own firmware with knowledge of the whole family of protocols.
Whoever rehearses with a description alone must not see it.
"""

X1, X2, XC, TS, TEND, AFTER_TX, XF, AFTER_RX = range(8)       # shared registers. The first three and XF carry words from R to C while receiving, and from C to O (and R) while sending
SEND, RECEIVE, STOP = 1, 2, 4                                  # what C tells R to do after a frame
ONE, NEXT_STUFF, STUFFED, ZERO = 256, 512, 512, 256            # flags above the address in an entry of the state tables
FLAG = [0] + [1] * 7 + [0]
SIZE = dict(xor4=4, sum4=4, fletcher=8, crc4=4, crc7=7, crc8=8)
MASK = dict(crc4=3, crc7=9, crc8=7)


def bits(value, n):
    return [value >> i & 1 for i in reversed(range(n))]


def number(b):
    return int("".join(map(str, b)) or "0", 2)


class Code:
    """Line code and stuffing as a machine with two words a state: what to do for a 0, and for a 1. The address of the next state stands in the low byte."""

    def __init__(self, p):
        self.p, n = p, p["stuff"]
        toggle = p["code"] == "toggle"
        levels = (0, 1) if toggle else (0,)
        kinds = ["plain", (None, 0)] + [(v, r) for r in range(1, n) for v in (0, 1)] + [("stuff", v) for v in (0, 1)]
        order = [(k, l) for k in kinds for l in (0, 1)]        # plain at 0 and 2, the start of the stuffed part at 4 and 6
        self.at = {s: 2 * i for i, s in enumerate(order)}
        self.levels = levels

    def level(self, bit, last):
        code = self.p["code"]
        return last ^ 1 - bit if code == "toggle" else bit ^ (code == "inverse")

    def bit(self, level, last):
        code = self.p["code"]
        return int(level == last) if code == "toggle" else level ^ (code == "inverse")

    def step(self, state, bit):
        """(next state, is this bit a stuffed one)"""
        kind, last = state
        now = self.level(bit, last) if self.p["code"] == "toggle" else 0
        if kind == "plain":
            return (kind, now), False
        if kind[0] == "stuff":
            return ((None, 0), now), True
        v, r = kind
        r = r + 1 if r and (v == bit or self.p["stuffing"] == "block") else 1
        return (("stuff", bit) if r == self.p["stuff"] else (bit, r), now), False

    def sending(self):
        """Entry for (state, data bit): next state, ONE if the wire goes to 1, NEXT_STUFF if a stuffed bit must follow."""
        table = {}
        for state, at in self.at.items():
            for data in (0, 1):
                kind, last = state
                bit = 1 - kind[1] if kind[0] == "stuff" else data
                after, _ = self.step(state, bit)
                table[at + data] = self.at[after] | ONE * self.level(bit, last) | NEXT_STUFF * (after[0][0] == "stuff")
        return table

    def receiving(self, base):
        """Entry for (state, level seen): next state, STUFFED if this bit is no data, ZERO if it is a 0, 1024 if a stuffed bit follows."""
        table = {}
        for state, at in self.at.items():
            for seen in (0, 1):
                kind, last = state
                bit = self.bit(seen, last)
                after, stuffed = self.step(state, bit)
                table[base + at + seen] = base + self.at[after] | STUFFED * stuffed | ZERO * (bit == 0) | 1024 * (after[0][0] == "stuff")
        return table


def check(kind, wire):
    """Check bits of a payload in wire order, as a number, the first bit highest."""
    if kind in MASK:
        n, r = SIZE[kind], 0
        for b in wire:
            top = r >> n - 1 ^ b
            r = r << 1 & (1 << n) - 1 ^ (MASK[kind] if top else 0)
        return r
    a = b = 0
    wire = wire + [0] * (-len(wire) % 4)
    for i in range(0, len(wire), 4):
        n = number(wire[i:i + 4])
        a = a ^ n if kind == "xor4" else (a + n) % (15 if kind == "fletcher" else 16)
        b = (b + a) % 15
    return b << 4 | a if kind == "fletcher" else a


class Link:
    def __init__(self, p):
        self.p = p
        self.B, self.H, self.w, self.dl = p["bit"], p["bit"] // 2, p["width"], p["deadline"]
        n = 3 if p["medium"] == "clock" else 2
        self.tx, self.rx = [f"p{i}" for i in p["pins"][:n]], [f"p{i}" for i in p["pins"][-n:]]
        self.rails, self.clock, self.gate = (p["medium"] == m for m in ("rails", "clock", "gate"))
        self.split, self.toggle = p["code"] == "split", p["code"] == "toggle"
        self.high, self.compact, self.flag, self.sync = p["order"] == "high", p["frame"] == "compact", p["frame"] == "flag", p["frame"] == "sync"
        self.size, self.kind, self.store = SIZE[p["check"]], p["check"], p["role"] == "store"
        self.code = Code(p)
        self.late = self.dl <= 48                               # every clock counts
        self.early = self.dl // 8                               # answer before the last moment, since pads and cables delay both ways (evals/far)
        self.labels = 0
        self.ahead = self.compact and self.B // 2 + self.dl < 100 and self.kind != "fletcher"     # C works on the first part of the word while the rest still arrives
        self.k = 4 if self.w == 8 else 8                        # bits in the first part of a word, always whole nibbles as they go over the wire
        self.prefix = FLAG if self.flag else bits(p["sync"], 5) if self.sync else []
        self.two_out = self.high and self.w > 11                # the payload goes to O in two parts
        self.two_in = self.w > 11

    def name(self, stem):
        self.labels += 1
        return f"{stem}{self.labels}"

    def packed(self, b):
        """Bits in sending order for the `send` routine, with the mark that ends them."""
        if self.high:
            return number(b + [1]) << 11 - len(b)
        return number(([1] + b[::-1]))

    END = property(lambda self: 2048 if self.high else 1)

    # ---------------------------------------------------------------- sending, for O and, with two rails, for R as well
    def sender(self, pin, low, high):
        """(how a frame is sent once A holds its first clock, the routine). `low` and `high` are what the pin does for the two levels."""
        half = self.H if self.split else self.B
        drive = lambda one, zero, then: [f"if B & {ONE} {then}h", f"drivet {pin} {zero} A", f"goto {then}", f"{then}h: drivet {pin} {one} A", f"{then}: add A {half}"]
        out = []
        out += ["send:"]
        if self.split:
            out += drive(low, high, "sm")                       # second half of the bit before
        out += [f"if B & {NEXT_STUFF} sp"]
        if self.high:
            out += ["if S & 2048 so", "shl S 1", "sp: ld B B 0", "goto sd", "so: sub S 2048", "shl S 1", "ld B B 1"]
        else:
            out += ["if S & 1 so", "shr S 1", "sp: ld B B 0", "goto sd", "so: shr S 1", "ld B B 1"]
        out += ["sd:", *drive(high, low, "sn"), f"if S != {self.END} send", "ret 0"]

        def fetch(register, maybe_empty=False):
            again, skip = self.name("f"), self.name("e")
            lines = [f"{again}: get S {register}", f"if S == 0 {again}"]
            if maybe_empty:
                return lines + [f"if S == {self.END} {skip}", "call send 00000000", f"{skip}:"]
            return lines + ["call send 00000000"]

        def frame():
            go = []
            if self.compact:
                first = self.name("b")
                go += [f"{first}: get B {XF}", f"if B == 0 {first}", f"mov S {self.END}"]
            else:
                entry = self.code.sending()[self.code.at["plain", 1] + self.prefix[0]]
                go += [f"mov B {entry}", f"mov S {self.packed(self.prefix[1:])}"]
            start = self.name("t")
            begin = lambda level, label: [f"{label}: get A {TS}", f"if A == 0 {label}", f"drivet {pin} {level} A"]     # nothing else between, since the deadline can be 12 clocks
            if self.compact:
                one = self.name("t")
                go += [f"if B & {ONE} {one}", *begin(low, start), f"goto {one}n", *begin(high, one), f"{one}n:"]
            else:
                go += begin(high if entry & ONE else low, start)
            go += [f"add A {half}"] + ([] if self.compact else ["call send 00000000"])
            stuffed = [f"add B {self.code.at[(None, 0), 0]}"]
            body = fetch(X1) + (fetch(X2, self.compact) if self.two_out else [])
            go += fetch(XC) + stuffed + body if self.compact else stuffed + body + fetch(XC)
            flush = self.name("n")
            go += [f"if B & {NEXT_STUFF} {flush}p", f"goto {flush}", f"{flush}p: call send 00000000", f"{flush}:"]
            if self.flag:
                go += ["shr B 7"] if self.toggle else [f"and B {ONE}"] if self.split else ["mov B 0"]
                go += [f"mov S {self.packed(self.prefix)}", "call send 00000000"]
            if self.split:
                go += drive(low, high, self.name("z"))
            return go

        return frame, out

    def o(self):
        pin = self.tx[1]
        levels = ("Z", "0") if self.rails else ("0", "1")
        frame, routine = self.sender(pin, *levels)
        out = []
        if self.store and self.p["first"] == "chip":            # the ready pulse: level 0 for one bit, without line code
            wait = self.name("t")
            out += [f"{wait}: get A {TS}", f"if A == 0 {wait}", f"drivet {pin} {levels[0]} A", f"add A {self.B}", *self.finish(pin)]
        out += ["next:", *frame(), *self.finish(pin), "goto next", *routine]
        return "\n".join(out), 1, self.code.sending()

    def finish(self, pin):
        """Say when the frame ends, let go on that clock, and empty the registers. TEND goes last and tells C that they are empty."""
        return [f"put A {TEND}", "mov S 0", f"put S {TS}", f"drivet {pin} Z A", f"put S {X1}", f"put S {X2}", f"put S {XC}", f"put S {XF}", f"put S {TEND}"]

    # ---------------------------------------------------------------- receiving
    def collect(self, n, register, mark=0):
        """Take n data bits. They arrive in C as a number with a 1 above it (high bit first), or shifted left with a 1 below it (low bit first)."""
        top, zero, have, bit = (self.name(s) for s in ("c", "o", "h", "v"))
        data = self.rx[0] if self.rails else self.rx[1]
        out = [f"mov S {1 if self.high else 1 << n}", f"{top}: samplet {data} A", f"add A {self.B}", f"branch 0 {zero}", "ld B B 1", f"goto {have}", f"{zero}: ld B B 0",
               f"{have}: if B & {STUFFED} {top}", "shl S 1" if self.high else "shr S 1", f"if B & {ZERO} {bit}", f"add S {1 if self.high else 1 << n}"]
        if self.high:
            out += [f"{bit}: if S < {1 << n} {top}"]
        else:
            out += [f"{bit}: if S & 1 {bit}e", f"goto {top}", f"{bit}e:"]
        return out + ([f"add S {mark}"] if mark else []) + [f"put S {register}"]

    KIND = 255                                                  # data word of R: the state entry after the first bit of a compact frame

    def taker(self):
        """The same as a routine, for compact frames. S comes in as `fresh(n)` and goes out as 2048 + data, or with the low bit first as data << 12 - n | 1."""
        data = self.rx[0] if self.rails else self.rx[1]
        out = ["take:", f"samplet {data} A", f"add A {self.B}", "branch 0 to", "ld B B 1", "goto th", "to: ld B B 0", f"th: if B & {STUFFED} take"]
        out += ["shl S 1", f"if B & {ZERO} tv", "add S 1", "tv: if S < 2048 take"] if self.high else ["shr S 1", f"if B & {ZERO} tv", "add S 2048", "tv: if S & 1 tr", "goto take"]
        # `ret 0` needs a 0 as the last sample: one of the two rails is low, and so is select
        return out + (["tr: branch 0 tz", f"sample {self.rx[1]}", "tz: ret 0"] if self.rails else [f"tr: sample {self.rx[0]}", "ret 0"])

    def taken(self, n, register, short=False):
        return [f"mov S {1 << 11 - n if self.high else 1 << n}", "call take 00000000"] + ([("sub S 1024" if self.high else "xor S 3")] if short else []) + [f"put S {register}"]

    def r(self):
        p, a = self.p, self.rx[0]
        base = 128 if self.rails else 0
        table = self.code.receiving(base)
        if self.rails:
            table.update(self.code.sending())
        sample = self.H // 2 if self.split else self.H
        out, dl = [], self.dl - 3 - self.early                  # a pin that changes on clock t shows as t + 2, and what is driven on clock A shows on A + 1
        parity = ["or A 1"] if not self.late else []            # so that no time is 0, which means "none"
        dl -= len(parity) + (self.rails and self.compact)       # there the second of two waits gives the time, one clock after the first
        if not self.store and p["first"] == "peer":             # the ready pulse of the other side
            low = self.rx[0]
            out += [f"wait {low} 0", f"wait {low} 1", "when A", "goto answer"]
        elif (p["first"] == "chip"):
            out += ["set A 401", f"put A {TS}", "goto drive"]
        # ---- a frame comes in
        last = 1
        for b in self.prefix:
            last = self.code.level(b, last)
        start = self.code.at[(None, 0) if self.prefix else "plain", last if self.toggle else 0] + base
        out += ["rx:"]
        if not self.rails:
            out += [f"wait {a} 0", "when A"]
        elif self.prefix:
            out += [f"wait {self.rx[self.code.level(self.prefix[0], 1)]} 0", "when A"]
        else:
            out += [f"look: sample {self.rx[0]}", "branch 0 lo", f"sample {self.rx[1]}", "branch 1 look", f"edge A {self.rx[1]}", "goto seen", f"lo: edge A {self.rx[0]}", "seen:"]
        out += [f"add A {len(self.prefix) * self.B + sample}", f"mov B {start}"]
        payload = [] if self.compact else self.collect(8, X1) + self.collect(self.w - 8, X2) if self.two_in else self.collect(self.w, X1)
        data = self.rx[0] if self.rails else self.rx[1]
        if self.compact:
            # the first bit says how long the payload is. It is remembered as the sign that C gets in XF
            out += [f"samplet {data} A", f"add A {self.B}", "branch 0 first", "ld B B 1", "goto which", "first: ld B B 0", f"which: if B & {ZERO} short"]
            out[-1] = "which:"
            out += [f"st B 0 {self.KIND}"] + self.taken(self.size, XC) + [f"add B {self.code.at[(None, 0), 0]}", f"ld S 0 {self.KIND}", f"if S & {ZERO} short"]
            long = self.taken(self.k, X1) + self.taken(self.w - self.k, X2) if self.two_in or self.ahead else self.taken(self.w, X1)
            brief = self.taken(4, X1, short=True) + self.taken(2, X2) if self.ahead else self.taken(6, X1, short=True)
            out += long + ["goto ended", "short:", *brief, "ended:"]
        else:
            out += payload + self.collect(self.size, XC)
        # ---- what next, and when did it end
        if self.rails:
            if self.flag:                                       # the last bit of the mark tells which rail is low at the end
                out += ["if B & 1024 more", "goto mark", f"more: add A {self.B}", f"mark: add A {8 * self.B}", f"samplet {data} A"]
            else:
                out += ["if B & 1024 more", "goto mark", f"more: samplet {data} A", "mark:"]
        # C has usually decided long before the end. Not if it can only decide after the last bit: then look at the line first, because `when` reaches back 15 clocks only
        ask, patient = [f"ask: get S {AFTER_RX}", "if S == 0 ask"], not self.flag and p["dialog"] == "fold"
        if not patient:
            out += ask
        if self.rails and self.compact:                         # which rail is low is not known any more
            out += [f"wait {self.rx[0]} 1", f"wait {self.rx[1]} 1", "when A"]
        elif self.rails:
            one, zero = (self.rx[0], self.rx[1]) if self.split else (self.rx[1], self.rx[0])
            second = lambda pin: [f"wait {pin} 0"] if self.split else []      # the last sample was in the first half of the bit, when this rail may still be high
            begin, *rest = [*second(one), f"sample {one}", f"wait {one} 1"]
            out += ["branch 1 high", *second(zero), f"wait {zero} 1", "goto idle", f"high: {begin}", *rest, "idle: when A"]   # the last sample is now a 0 in any case: `ret 0` in the sender needs that
        else:
            out += [f"wait {a} 1", "when A"]
        if patient:
            out += ask
        out += [f"if S & {SEND} answer", "mov B 0", f"put B {AFTER_RX}", f"if S & {RECEIVE} rx", "goto end"]
        # ---- the chip sends
        out += [f"answer: add A {dl}", *parity, f"put A {TS}", "drive:"]
        if self.gate:
            wait = self.name("w")
            out += [f"drivet {self.tx[0]} 0 A", f"mov S 0", f"put S {AFTER_RX}", f"{wait}: get A {TEND}", f"if A == 0 {wait}", f"drivet {self.tx[0]} Z A @4"]
        elif self.clock:
            out += ["tick: " + f"drivet {self.tx[2]} 0 A", f"add A {self.H}", f"drivet {self.tx[2]} 1 A", f"add A {self.H}", "mov S 0", f"put S {AFTER_RX}"]
            out += ["mov B A", "sub B 5", "until B", f"get S {TEND}", "if S != A tick", f"drivet {self.tx[2]} Z A @4"]
        else:
            pulse = self.store and p["first"] == "chip"
            frame, routine = self.sender(self.tx[0], "0", "Z")
            if pulse:                                           # only once, at the very start
                out += ["if A != 401 real", f"drivet {self.tx[0]} 0 A", f"add A {self.B}", "goto off", "real:"]
            out += ["mov S 0", f"put S {AFTER_RX}", *frame(), f"off: drivet {self.tx[0]} Z A @4"]
        out += [f"then: get S {AFTER_TX}", "if S == 0 then", "mov B 0", f"put B {AFTER_TX}", "add A 3", f"if S & {SEND} answer", f"if S & {RECEIVE} rx", "goto end"]
        if self.rails:
            out += routine
        if self.compact:
            out += self.taker()
        return "\n".join(out + ["end: sleep 1"]), 1, table

    # ---------------------------------------------------------------- the conversation
    def tables(self):
        """Contributions of parts of the payload to the check. They are combined with xor or add, and `fold` finishes."""
        kind, n = self.kind, self.size
        place = 12 - n if self.high else 0

        def part(width, shift, value):
            word = value << shift
            wire = bits(word, width)
            wire = wire if self.high else wire[::-1]
            if kind in ("sum4", "fletcher"):
                wire += [0] * (-width % 4)
                nibbles = [number(wire[i:i + 4]) for i in range(0, len(wire), 4)]
                if kind == "sum4":
                    return sum(nibbles) % 16 << place
                return sum(nibbles) % 15 | sum((len(nibbles) - i) * v for i, v in enumerate(nibbles)) % 15 << 6
            c = check(kind, wire)
            return c << place if self.high else number(bits(c, n)[::-1])

        self.where, memory, at = {}, {}, 0

        def add(name, values):
            nonlocal at
            self.where[name] = at
            for v in values:
                memory[at] = v
                at += 1

        w = self.w
        k = self.k
        rest = w - k
        first, second = (rest, 0) if self.high else (0, k)      # shifts of the two parts
        add("a", [part(w, first, v) for v in range(16)])
        if k == 8:
            add("b", [part(w, first + 4, v) for v in range(16)])
        add("c", [part(w, second, v) for v in range(1 << rest)])
        if self.compact:
            add("d", [part(6, 2 if self.high else 0, v) for v in range(16)])
            add("e", [part(6, 0 if self.high else 4, v) for v in range(4)])
        if kind == "sum4" and not self.high:
            add("turn", [number(bits(v, 4)[::-1]) for v in range(16)])
        if kind == "fletcher":
            add("fold", [v % 15 if self.high else number(bits(v % 15, 4)[::-1]) for v in range(64)])
        for name in ("word", "answer", "stage", "record", "want", "fresh"):
            add(name, [0])
        return memory

    def checker(self):
        """Routine: the check of the payload in A, in S. Changes A and B."""
        at, w, k, rest = self.where, self.w, self.k, self.w - self.k
        op = "add" if self.kind in ("sum4", "fletcher") else "xor"
        out = ["check:"] + (["if A < 64 small"] if self.compact else [])
        if self.high:
            out += ["mov S A", f"and S {(1 << rest) - 1}", f"ld S S {at['c']}", f"shr A {rest}"]
        else:
            out += ["mov S A", f"shr S {k}", f"ld S S {at['c']}", f"and A {(1 << k) - 1}"]
        if k == 8:
            out += ["mov B A", "and B 15", f"ld B B {at['a']}", f"{op} S B", "shr A 4", f"ld B A {at['b']}", f"{op} S B"]
        else:
            out += [f"ld B A {at['a']}", f"{op} S B"]
        fold = []
        if self.kind == "sum4":
            fold = ["and S 3840"] if self.high else ["and S 15", f"ld S S {at['turn']}"]
        elif self.kind == "fletcher":
            fold = ["mov B S", "and B 63", f"ld B B {at['fold']}", "shr S 6", f"ld S S {at['fold']}"] + (["shl S 4", "add S B", "shl S 4"] if self.high else ["shl B 4", "add S B"])
        if self.compact:
            small = (["mov S A", "and S 3", f"ld S S {at['e']}", "shr A 2"] if self.high else ["mov S A", "shr S 4", f"ld S S {at['e']}", "and A 15"]) + [f"ld B A {at['d']}", f"{op} S B"]
            out += (["goto fold"] if fold else ["ret 0"]) + ["small:", *small] + (["fold:"] if fold else [])
        return out + fold + ["ret 0"]

    def wrap(self, r):
        return [f"and {r} {(1 << self.w) - 1}"] if self.w <= 11 else [f"shl {r} {16 - self.w}", f"shr {r} {16 - self.w}"]

    def transform(self, r):
        return [f"xor {r} {self.p['key']}"] if self.p["op"] == "XOR" else [f"add {r} {self.p['key']}", *self.wrap(r)]

    def invert(self, r, spare):
        ones = (1 << self.w) - 1
        return [f"xor {r} {ones}"] if ones <= 4095 else [f"set {spare} {ones}", f"xor {r} {spare}"]

    def incoming(self):
        """The next frame. Its word is in B, and it goes to `good` if the check fits."""
        at, w = self.where, self.w
        clear = lambda *registers: ["mov B 0"] + [f"put B {r}" for r in registers]
        if not self.compact:
            out = [f"r1: get A {X1}", "if A == 0 r1"]
            if self.high:
                out += ["sub A 256", f"shl A {w - 8}", f"r2: get B {X2}", "if B == 0 r2", f"sub B {1 << w - 8}", "add A B"] if self.two_in else [f"sub A {1 << w}"]
            else:
                out += ["shr A 1"] + ([f"r2: get B {X2}", "if B == 0 r2", "shr B 1", "shl B 8", "add A B"] if self.two_in else [])
            out += [f"st A 0 {at['word']}", "call check 00000000", f"r3: get A {XC}", "if A == 0 r3"]
            out += [f"shl A {12 - self.size}", "and A 4095"] if self.high else ["shr A 1"]
            return out + clear(X1, X2, XC) + [f"ld B 0 {at['word']}", "if A == S good"]
        # the check came first, so it is ready when the last bit of the word arrives
        out = [f"r3: get S {XC}", "if S == 0 r3", *clear(XC)]
        out += [f"shl S {12 - self.size}", "and S 4095"] if self.high else [f"shr S {12 - self.size}"]
        out += [f"st S 0 {at['want']}", f"r1: get A {X1}", "if A == 0 r1", f"put B {X1}"]
        if self.high:
            out += ["if A < 2048 rshort", "sub A 2048"] + ([f"shl A {w - 8}", f"r2: get B {X2}", "if B == 0 r2", "sub B 2048", "add A B"] + clear(X2) if self.two_in else []) + ["goto rx", "rshort: sub A 1024", "rx:"]
        elif self.two_in:
            out += ["if A & 2 rshort", "shr A 4", f"r2: get B {X2}", "if B == 0 r2", f"shr B {20 - w}", "shl B 8", "add A B"] + clear(X2) + ["goto rx", "rshort: shr A 6", "rx:"]
        else:
            out += ["if A & 1 rlong", "shr A 6", "goto rx", f"rlong: shr A {12 - w}", "rx:"]
        return out + [f"st A 0 {at['word']}", "call check 00000000", f"ld A 0 {at['want']}", f"ld B 0 {at['word']}", "if A == S good"]

    def hurry(self):
        """`incoming` that works ahead. The word ends up in A, and S is 0 if the check fits."""
        at, w, k, rest = self.where, self.w, self.k, self.w - self.k
        add = self.kind == "sum4"
        op, tidy = ("sub", [f"and S {15 << (8 if self.high else 0)}"]) if add else ("xor", [])
        out = [f"r3: get S {XC}", "if S == 0 r3", "mov B 0", f"put B {XC}"]
        out += [f"shl S {12 - self.size}", "and S 4095"] if self.high else [f"shr S {12 - self.size}"] + ([f"ld S S {at['turn']}"] if add else [])
        out += [f"r1: get A {X1}", "if A == 0 r1", "if A < 2048 brief" if self.high else "if A & 2 brief"]

        def second(bits, table, name):
            shift = [] if self.high else [f"shl A {k if bits == rest and name == 'r2' else 4}"]
            return [f"{name}: get A {X2}", f"if A == 0 {name}", "sub A 2048" if self.high else f"shr A {12 - bits}", f"ld B A {at[table]}", f"{op} S B", *shift, f"get B {X1}", "add A B"]

        def first(bits, left, mark):
            return [f"sub A {mark}", "mov B A", f"shl B {left}", f"put B {X1}"] if self.high else [f"shr A {12 - bits}", f"put A {X1}"]

        out += first(k, rest, 2048)
        out += ["mov B A", "and B 15", f"ld B B {at['a']}", f"{op} S B", "shr A 4", f"ld B A {at['b']}", f"{op} S B"] if k == 8 else [f"ld B A {at['a']}", f"{op} S B"]
        out += tidy + second(rest, "c", "r2") + ["goto got", "brief:"] + first(4, 2, 1024) + [f"ld B A {at['d']}", f"{op} S B"] + tidy + second(2, "e", "r4")
        return out + ["got:"]

    def quick(self):
        """C for compact frames with a short deadline. First the first bit of the answer, then its check, then the rest, and the books last."""
        p, w, memory = self.p, self.w, self.tables()
        at, dialog, fold = self.where, p["dialog"], p["dialog"] == "fold"
        tell = lambda register, what: [f"mov S {what}", f"put S {register}"]
        begin, end = self.select(split=True) if self.clock else ([], self.sent())
        nothing = ["set B 65535", f"put B {X2}"] + (["mov B 0", f"st B 0 {at['fresh']}"] if w == 15 else [])
        memory[at["fresh"]] = 1
        out = []
        if p["first"] == "chip" and self.store:                 # the ready pulse
            out += tell(AFTER_TX, RECEIVE) + (self.select() if self.clock else self.sent())
        if not self.store:
            out += [f"mov A {p['key']}", *nothing, "goto reply"]
        out += ["recv:"]
        if self.store or fold:
            out += [f"ld A 0 {at['stage']}"] + (["if A == 0 ru"] if fold else []) + [f"mov S {SEND}", "if A != 2 rs", f"mov S {STOP}", f"rs: put S {AFTER_RX}", "ru:"]
        else:
            out += tell(AFTER_RX, SEND)
        out += self.hurry()
        out += ["if S != 0 bad"]
        if fold:
            out += [f"ld B 0 {at['stage']}", "if B == 0 first"]
        out += [f"put A {X2}"]                                  # for the record
        if dialog in ("fold", "chain"):
            out += [f"ld B 0 {at['answer']}", "xor A B"]
        out += self.transform("A")
        table, start = self.code.sending(), self.code.at["plain", 1 if self.toggle else 0]
        out += ["reply:", f"mov B {table[start] | 1024}", "if A < 64 rp", f"mov B {table[start + 1] | 1024}", f"rp: put B {XF}"]
        if self.store:
            out += [f"ld B 0 {at['stage']}", "if B == 2 over"]
        out += [f"st A 0 {at['word']}"] + begin + ([f"ld A 0 {at['word']}"] if begin else [])
        out += ["call check 00000000", f"add S {1 << (11 - self.size) if self.high else 1 << self.size}", f"put S {XC}", f"get B {X2}", f"st B 0 {at['record']}", f"ld A 0 {at['word']}"]
        if self.high:
            if self.two_out:
                long = ["mov B A", f"shr A {w - 8}", "shl A 4", "add A 8", f"put A {X1}", f"and B {(1 << w - 8) - 1}", f"shl B {12 - (w - 8)}", f"add B {1 << 11 - (w - 8)}", f"put B {X2}"]
            else:
                long = [f"shl A {12 - w}", f"add A {1 << 11 - w}", f"put A {X1}"]
            out += ["if A < 64 tiny", *long, "goto put", "tiny: shl A 6", "add A 32", f"put A {X1}"] + ([f"mov B {self.END}", f"put B {X2}"] if self.two_out else []) + ["put:"]
        else:
            long = [f"add A {1 << w}"] if w <= 11 else [f"set B {1 << w}", "add A B"]
            out += ["if A < 64 tiny", *long, "goto put", "tiny: add A 64", f"put: put A {X1}"]
        # ---- the books: what comes after this frame
        last = RECEIVE if self.store else STOP
        out += [f"ld B 0 {at['stage']}", f"mov S {RECEIVE}"] + (["if B == 3 final"] if dialog == "train" else [])
        out += [f"ld A 0 {at['record']}", "shr A 15", "if A & 1 said"]         # a request, or an answer to a damaged frame: nothing has changed
        if dialog == "chain":
            out += ["if B == 1 final", "mov B 1", f"st B 0 {at['stage']}", f"ld A 0 {at['record']}", f"st A 0 {at['answer']}", "goto said"]
        if dialog == "train":
            out += [f"ld A 0 {at['record']}", "if A & 1 twice", "goto final", "twice: mov B 3", f"st B 0 {at['stage']}", f"mov S {SEND}", f"ld A 0 {at['word']}", f"st A 0 {at['answer']}", "goto said"]
        out += ["final: mov B 2", f"st B 0 {at['stage']}", f"mov S {last}", f"said: put S {AFTER_TX}", "call told 00000000"] + end
        if dialog == "train" or not self.store:
            out += [f"ld A 0 {at['stage']}"]
        if dialog == "train":
            out += ["if A != 3 onward", f"ld A 0 {at['answer']}", *self.transform("A"), *nothing, "goto reply", "onward:"]
        out += (["goto recv"] if self.store else ["if A != 2 recv", "goto end"])
        # ---- the rarer cases
        out += ["bad: set B 32768", "or B A", f"put B {X2}"] + (tell(AFTER_RX, SEND) if fold else [])
        out += ([f"mov A {p['key']}"] if p["error"] == "repeat" else self.invert("A", "B")) + ["goto reply"]
        if fold:
            out += [f"first: st A 0 {at['record']}", f"st A 0 {at['answer']}", "mov B 1", f"st B 0 {at['stage']}", *tell(AFTER_RX, RECEIVE), "mov B 0", f"put B {X1}", f"put B {X2}", "call told 00000000", "goto recv"]
        if self.store:
            out += [f"over: get B {X2}", f"st B 0 {at['record']}", "call told 00000000", "goto end"]
        out += self.teller()
        memory[at["record"]] = 65535
        return "\n".join(out + self.checker() + ["end: sleep 1"]), 1, memory

    def teller(self):
        """Routine: tell the host about the newest frame, once it is over: R then clears AFTER_RX. 65535 means: told already."""
        at, fresh = self.where["record"], self.where["fresh"]
        if self.w == 15:                                        # a damaged frame with a word of ones is 65535 itself
            after = ["host byte A", "ret 0", "quiet: mov A 1", f"st A 0 {fresh}", "ret 0"] if self.ahead else ["mov B 0", f"st B 0 {fresh}", "host byte A", "quiet: ret 0"]
            return ["told:", f"ld A 0 {fresh}", "if A == 0 quiet", f"ld A 0 {at}", f"over1: get B {AFTER_RX}", "if B != 0 over1", *after]
        return ["told:", f"ld A 0 {at}", "set B 65535", "if A == B quiet", f"st B 0 {at}", f"over1: get B {AFTER_RX}", "if B != 0 over1", "host byte A", "quiet: ret 0"]

    def c(self):
        if self.ahead:
            return self.quick()
        p, w, memory = self.p, self.w, self.tables()
        at, dialog = self.where, p["dialog"]
        tell = lambda register, what: [f"mov S {what}", f"put S {register}"]
        out = []
        if p["first"] == "chip" and self.store:                 # the ready pulse
            out += tell(AFTER_TX, RECEIVE) + (self.select() if self.clock else self.sent())
        if not self.store:
            out += tell(AFTER_TX, RECEIVE) + [f"mov A {p['key']}", "goto reply"]
        # ---- a frame comes in
        out += ["recv:"]
        if dialog != "fold":
            out += [f"ld A 0 {at['stage']}", f"mov S {SEND}", "if A != 2 rs", f"mov S {STOP}", f"rs: put S {AFTER_RX}"]
        else:
            out += [f"ld A 0 {at['stage']}", "if A == 0 ru", f"mov S {SEND}", "if A != 2 rs", f"mov S {STOP}", f"rs: put S {AFTER_RX}", "ru:"]
        out += self.incoming()
        # ---- damaged: only the first word can be
        fresh = ["mov A 1", f"st A 0 {at['fresh']}"] if w == 15 else []
        out += (tell(AFTER_RX, SEND) if dialog == "fold" else []) + ["set A 32768", "or A B", f"st A 0 {at['record']}", *fresh]      # R waits for this, so it goes first
        out += tell(AFTER_TX, RECEIVE)
        out += [f"mov A {p['key']}"] if p["error"] == "repeat" else ["mov A B", *self.invert("A", "B")]
        out += ["goto reply"]
        # ---- good
        out += ["good:", f"st B 0 {at['record']}", *fresh, f"ld A 0 {at['stage']}", "if A == 2 over"]
        last = RECEIVE if self.store else STOP
        ends = [f"mov A 2", f"st A 0 {at['stage']}", *tell(AFTER_TX, last)]
        if dialog in ("fold", "chain"):
            out += ["if A == 1 second", "mov A 1", f"st A 0 {at['stage']}", f"st B 0 {at['answer']}"]
            if dialog == "fold":
                out += [*tell(AFTER_RX, RECEIVE), "call told 00000000", "goto recv"]
            else:
                out += [*tell(AFTER_TX, RECEIVE), "mov A B", *self.transform("A"), "goto reply"]
            out += ["second:", *ends, f"ld A 0 {at['answer']}", "xor A B", *self.transform("A")]
        elif dialog == "single":
            out += [*ends, "mov A B", *self.transform("A")]
        else:
            out += [*ends, "mov A B", *self.transform("A"), "if B & 1 twice", "goto reply", "twice:", *tell(AFTER_TX, SEND), f"st A 0 {at['answer']}", "mov B 3", f"st B 0 {at['stage']}"]
        # ---- send the word in A
        begin, end = self.select(split=True) if self.clock else ([], self.sent())
        out += ["reply:", f"st A 0 {at['word']}"]
        if not self.compact:                                    # the prefix leaves time for the rest
            out += begin + (["again:", f"ld A 0 {at['word']}"] if begin else [])
        if self.compact:
            table = self.code.sending()
            start = self.code.at["plain", 1 if self.toggle else 0]
            out += [f"mov B {table[start] | 1024}", "if A < 64 rp", f"mov B {table[start + 1] | 1024}", f"rp: put B {XF}"]
        out += ["call check 00000000", f"add S {1 << (11 - self.size) if self.high else 1 << self.size}", f"put S {XC}", f"ld A 0 {at['word']}"]
        if self.high:
            if self.two_out:
                long = ["mov B A", f"shr A {w - 8}", "shl A 4", "add A 8", f"put A {X1}", f"and B {(1 << w - 8) - 1}", f"shl B {12 - (w - 8)}", f"add B {1 << 11 - (w - 8)}", f"put B {X2}"]
            else:
                long = [f"shl A {12 - w}", f"add A {1 << 11 - w}", f"put A {X1}"]
            if self.compact:
                out += ["if A < 64 tiny", *long, "goto put", "tiny: shl A 6", "add A 32", f"put A {X1}"] + ([f"mov B {self.END}", f"put B {X2}"] if self.two_out else []) + ["put:"]
            else:
                out += long
        else:
            long = [f"add A {1 << w}"] if w <= 11 else [f"set B {1 << w}", "add A B"]
            out += (["if A < 64 tiny", *long, "goto put", "tiny: add A 64", "put:"] if self.compact else long) + [f"put A {X1}"]
        if self.compact:
            out += begin
        out += ["call told 00000000"] + end
        stage = [f"ld A 0 {at['stage']}"]
        if dialog == "train":
            soon = self.select(split=True)[0] if self.clock and not self.compact else []           # the second reply follows at once: select first
            out += stage + ["if A != 3 onward", *soon, "mov A 2", f"st A 0 {at['stage']}", *tell(AFTER_TX, last), f"ld A 0 {at['answer']}", *self.transform("A")]
            out += ([f"st A 0 {at['word']}", "goto again"] if soon else ["goto reply"]) + ["onward:"]
        elif not self.store:
            out += stage
        out += ["goto recv"] if self.store else ["if A != 2 recv"]
        out += ["over: call told 00000000", "goto end"]
        out += self.teller()
        memory[at["record"]] = 65535
        return "\n".join(out + self.checker() + ["end: sleep 1"]), 1, memory

    def sent(self):
        """Wait until O has sent a frame and emptied the registers."""
        a, b = self.name("u"), self.name("u")
        return [f"{a}: get A {TEND}", f"if A == 0 {a}", f"{b}: get A {TEND}", f"if A != 0 {b}"]

    def select(self, split=False):
        a, b, c = (self.name("k") for _ in range(3))
        begin = [f"{a}: get A {TS}", f"if A == 0 {a}", f"drivet {self.tx[0]} 0 A"]
        end = [f"{b}: get A {TEND}", f"if A == 0 {b}", f"drivet {self.tx[0]} Z A", f"{c}: get A {TEND}", f"if A != 0 {c}"]
        return (begin, end) if split else begin + end


def program(p):
    link = Link(p)
    return [link.o(), link.r(), link.c()]
