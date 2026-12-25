"""EM4100: the chip is the tag of a key fob at 125 kHz. 64 bits of 512 microseconds, as a change in the middle: nine ones, ten rows of four bits with a
parity bit, four parity bits over the columns, and a zero. A one is high first, then low, as in sigrok's recordings of real tags. p0 switches the coil.
The chip gets the 40-bit number and works out all 14 parity bits."""
from typing import NamedTuple

from evals.field.grid import grid


class Case(NamedTuple):
    name: str
    number: int


WIRES = {"p0": "push-pull"}
STACK = [("em4100", {"data": 0}, {})]
LEFT_OUT = {"bit"}
WIDTHS = {0: (grid(12288, 2), grid(12288, 2))}                # half a bit is 32 periods of 125 kHz


def cases():
    return [Case("a fob", 0x1234567890), Case("zeros", 0), Case("ones", 0xFFFFFFFFFF), Case("another", 0x8421DEB7A0)]


def limit(case):
    return 5000 + 24576 * 66


def shown(case):
    out = [("header", "Header")]
    for k in range(10):
        out += [("version-customer", "Version/customer: ") if k < 2 else ("data", "Data: "), ("rowparity-ok", "Row parity: OK")]
        out[-2] = (out[-2][0], out[-2][1] + f"{case.number >> 36 - 4 * k & 15:X}")
    return out + [("stopbit", "Stop bit")] + [("colparity-ok", f"Column parity {k}: OK") for k in range(1, 5)] + [("tag", f"Tag: {case.number:010X}")]


def program(case):
    # data: 0 to 2 the number, its top digit first. From 4 the eleven rows. Shared: 0 parity of the columns, 1 the row being sent
    return [("""
        drive p0 0
        set B 0
row:    mov A B
        shr A 2
        ld S A 0                ; the word that holds this digit
        mov A B
        and A 3
        shl A 2
        shl S A
        shr S 12
        get A 0
        xor A S
        put A 0
        mov A S
        shr A 2
        xor A S
        and A 3
        shl S 1
        if A == 1 odd
        if A != 2 even
odd:    or S 1
even:   st S B 4
        add B 1
        if B != 10 row
        get S 0
        shl S 1                 ; the columns, and the zero at the end
        st S B 4
        set A 3000
        set B 3
        put B 1
        set B 12288             ; half a bit
        drivet p0 0 A           ; a tag repeats without a pause, so the reader sees the zero at the end of the last round first
        add A B
        drivet p0 1 A
        add A B
        set S 1023              ; nine ones. The lowest one marks the end
bit:    if S & 512 one
        drivet p0 0 A
        add A B
        drivet p0 1 A
        goto next
one:    drivet p0 1 A
        add A B
        drivet p0 0 A
next:   add A B
        shl S 1
        and S 1023
        if S != 512 bit
        get S 1
        add S 1
        put S 1
        if S == 15 end
        ld S S 0
        shl S 5
        or S 16
        goto bit
end:    drivet p0 0 A
""", 1, {0: case.number >> 24, 1: case.number >> 8 & 0xFFFF, 2: (case.number & 255) << 8})]
