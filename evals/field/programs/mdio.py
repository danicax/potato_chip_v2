"""MDIO (IEEE 802.3, clause 22), 2 MHz: reads and writes the registers of an Ethernet transceiver. p0 MDC, p1 MDIO with a pull-up."""
from typing import NamedTuple

from evals.field.grid import clocked


class Case(NamedTuple):
    name: str
    read: bool
    device: int
    register: int
    word: int


WIRES = {"p0": "push-pull", "p1": "open-drain/pull-up"}
STACK = [("mdio", {"mdc": 0, "mdio": 1}, {})]
LEFT_OUT = {"bit-val"}
DRIVES_HIGH = True              # both sides may, in turns. The resistor only holds the wire in between


def together(rows):
    """IEEE 802.3, 22.2.2 and 22.3: the clock is high and low for at least 160 ns, with at least 400 ns from one to the next. Data must stand 10 ns before and behind"""
    return clocked(rows, 0, 7.7, 7.7, (19.2, None), {1: (1, 1)})


def cases():
    return [Case("read identity", True, 1, 2, 0x0141), Case("read ones", True, 31, 31, 0xFFFF), Case("read zeros", True, 0, 0, 0),
            Case("write", False, 5, 0, 0x9140), Case("write edges", False, 16, 30, 0x8001), Case("write ones", False, 10, 21, 0xFFFF)]


def limit(case):
    return 2200


def shown(case):
    word = "READ: " if case.read else "WRITE:"
    return [("frame", "PRE #32"), ("frame", "ST (Clause 22)"), ("frame", f"OP: {word[:-1] if not case.read else 'READ'}"), ("frame", f"PHYAD: {case.device:02d}"),
            ("frame", f"REGAD: {case.register:02d}"), ("frame", "TA"), ("frame", f"DATA: {case.word:04X}"),
            ("decode", f"{word} {case.word:04X} PHYAD: {case.device:02d} REGAD: {case.register:02d}")]


def peer(case):
    """The transceiver sends after a rising clock. It takes over with a 0 in the second half of the turnaround."""
    edges, clock, out = 0, "0", "Z"
    while True:
        row = yield {"p0": "Z", "p1": out}
        old, clock = clock, row["p0"].level if row["p0"].level in "01" else clock
        if (old, clock) == ("0", "1"):
            edges += 1
            if case.read and edges >= 47:
                bit = 0 if edges == 47 else case.word >> 63 - edges & 1 if edges < 64 else 1
                out = "Z" if bit else "0"


def told(case):
    return [case.word] if case.read else []


def program(case):
    # data: 0 the first 14 bits of the frame, at the top of the word, 1 the word to write, 2 whether to read
    return [("""
        drive p0 0
        drive p1 1
        sleep 20
        loop 2 32               ; 32 ones
        drive p0 1 @12
        drive p0 0 @12
        ld S 0 0
        ld A 0 2
        set B 32768
bit:    if S & B one
        drive p1 0
        goto up
one:    drive p1 1
up:     sleep 5
        drive p0 1 @12
        drive p0 0
        shr B 1
        if B == 2 half          ; 14 bits are out
        if B != 0 bit
        drive p1 Z
        goto end
half:   if A == 1 read
        if A == 2 bit           ; the last two bits of data
        drive p1 1              ; turnaround: 1 and 0
        sleep 7
        drive p0 1 @12
        drive p0 0
        drive p1 0
        sleep 7
        drive p0 1 @12
        drive p0 0
        set A 2
        set B 32768
        ld S 0 1
        goto bit
read:   drive p1 Z
        sleep 8
        loop 2 2                ; turnaround, the second half belongs to the other side
        drive p0 1 @12
        drive p0 0 @12
        loop 3 16
        in p1                   ; just before the edge
        drive p0 1 @12
        drive p0 0 @11
        host byte S
end:    sleep 1
""", 1, {0: 1 << 14 | (2 if case.read else 1) << 12 | case.device << 7 | case.register << 2, 1: case.word if not case.read else 0, 2: int(case.read)})]
