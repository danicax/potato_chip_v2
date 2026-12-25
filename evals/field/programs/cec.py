"""HDMI-CEC: the wire through which a TV and a player switch each other on and off. p0, only pulled low. The device that is addressed confirms every
byte by holding the wire low in the tenth bit. To everybody (address 15), a low tenth bit would mean no. The host hears the level of each tenth bit."""
from typing import NamedTuple

from evals.field.grid import pulses


class Case(NamedTuple):
    name: str
    content: bytes
    answers: int                # how many bytes the other device confirms
    meaning: str


WIRES = {"p0": "open-drain/pull-up"}
STACK = [("cec", {"cec": 0}, {})]
LEFT_OUT = {"bit"}
EVERY = 48
UNIT = 4800                     # 0.1 ms
WIDTHS = {0: ([(UNIT * k * 0.99, UNIT * k * 1.01) for k in (6, 15, 37)], [(UNIT * k * 0.99, UNIT * k * 1.01) for k in (8, 9, 18)])}         # a one, a zero, the start, and what is left of each bit


def together(rows):
    """Low and high of a bit make 2.4 ms, and 4.5 in the start. The standard allows 2.05 to 2.75 and 4.3 to 4.7, we only 1 % more or less"""
    found = pulses(rows, 0)
    for (at, level, low), (_, _, high) in zip(found, found[1:]):
        whole = UNIT * (45 if low > UNIT * 30 else 24)
        if not level and abs(low + high - whole) > whole / 100:
            return f"a bit of {low} + {high} clocks at clock {at}, instead of {whole} in all"
    return None


def cases():
    return [Case("standby to all", b"\x0f\x36", 0, "HDR: TV, Broadcast | OPC: STANDBY | R: ACK"),
            Case("is anybody there", b"\x40", 0, "HDR: Playback_1, TV | OPC: PING | R: NACK"),
            Case("active source", b"\x4f\x82\x10\x00", 0, "HDR: Playback_1, Broadcast | OPC: ACTIVE_SOURCE | OPS: 0x10, 0x00 | R: ACK"),
            Case("switch the TV on", b"\x40\x04", 2, "HDR: Playback_1, TV | OPC: IMAGE_VIEW_ON | R: ACK")]


def limit(case):
    return UNIT * (45 + 240 * len(case.content) + 60)


def shown(case):
    out = [("st", "ST")]
    for k, b in enumerate(case.content):
        last, good = k == len(case.content) - 1, case.content[0] & 15 == 15 or k < case.answers
        out += [("byte", f"0x{b:02x}"), ("eom-1", "EOM=Y") if last else ("eom-0", "EOM=N"), ("ack", "ACK") if good else ("nack", "NACK")]
    return out + [("frame", ":".join(f"{b:02x}" for b in case.content)), ("section", case.meaning)]


def peer(case):
    """Counts falling edges. The first is the start, and then every tenth is a confirmation: hold it low for 1.5 ms."""
    falls, clock, until, last = 0, 0, 0, "1"
    while True:
        row = yield {"p0": "0" if clock < until else "Z"}
        level, clock = row["p0"].level, clock + 1
        if (last, level) == ("1", "0"):
            falls += 1
            if falls > 1 and (falls - 1) % 10 == 0 and (falls - 1) // 10 <= case.answers:
                until = clock + 15 * UNIT
        last = level


def told(case):
    return [0 if k < case.answers else 1 for k in range(len(case.content))]


def program(case):
    # B is 0.1 ms. A is the clock and only grows by that, so the errors of the steps between do not add up
    wait = lambda units: f"loop 2 {units}\nadd A B\nuntil A"
    return [(f"""
        set A 4000
        set B {UNIT}
        until A
        drive p0 0              ; start: 3.7 ms low, 4.5 in all
        {wait(37)}
        drive p0 Z
        {wait(8)}
byte:   put A 1
        get B 0                 ; which byte
        ld S B 1
        shl S 2
        or S 1                  ; below the byte the end bit, and below that a one, to see the end
        add B 1
        put B 0
        ld A 0 0
        if A != B more
        or S 2
more:   get A 1
        set B {UNIT}
bit:    drive p0 0
        if S & 512 one
        {wait(15)}
        drive p0 Z
        {wait(9)}
        goto next
one:    {wait(6)}
        drive p0 Z
        {wait(18)}
next:   shl S 1
        and S 1023
        if S != 512 bit
        drive p0 0              ; the tenth bit: a one, unless the other device holds it
        {wait(6)}
        drive p0 Z
        {wait(4)}
        sleep 2400
        sample p0
        branch 1 high
        host byte 0
        goto rest
high:   host byte 1
rest:   {wait(14)}
        get B 0
        ld S 0 0
        if B != S byte
""", 1, {0: len(case.content), **{1 + k: b for k, b in enumerate(case.content)}})]
