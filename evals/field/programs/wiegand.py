"""Wiegand, 26 bits: a card reader at a door. p0 D0 and p1 D1 are held high by resistors and only pulled low: a short pulse on one of them is a bit.
The chip gets the number of the building and of the card and adds the two parity bits: even over the first half, odd over the second."""
from typing import NamedTuple

from evals.field.grid import pulses


class Case(NamedTuple):
    name: str
    building: int
    card: int


WIRES = {"p0": "open-drain/pull-up", "p1": "open-drain/pull-up"}
STACK = [("wiegand", {"d0": 0, "d1": 1}, {"bitwidth_ms": 2})]
LEFT_OUT = {"bit"}
EVERY = 48                      # the decoder looks at every sample, so it gets one per microsecond
WIDTHS = {n: ([(2160, 2640)], [(9600, None)]) for n in (0, 1)}            # 50 us, at least 200 us apart


def together(rows):
    """Both wires carry one row of bits, so a pulse on one and the next on the other must be 200 us apart as well"""
    starts = sorted(at for n in (0, 1) for at, level, _ in pulses(rows, n) if not level)
    return next((f"two bits only {b - a} clocks apart, at clock {a}" for a, b in zip(starts, starts[1:]) if b - a < 9600), None)


def cases():
    return [Case("zeros", 0, 0), Case("ones", 255, 65535), Case("a card", 123, 45678), Case("edges", 1, 0x8001), Case("one bit", 0, 0x0800)]


def limit(case):
    return 800_000


def shown(case):
    bits = f"{case.building:08b}{case.card:016b}"
    bits = str(bits[:12].count("1") % 2) + bits + str(1 - bits[12:].count("1") % 2)
    return [("state", "26 bits " + bits)]


def program(case):
    fold = "\n".join(f"mov B A\nshr B {n}\nxor A B" for n in (8, 4, 2, 1)) + "\nand A 1"      # the parity of A
    return [(f"""
        ld S 0 0
        shl S 4
        ld A 0 1
        shr A 12
        or S A                  ; the first twelve
        mov A S
        {fold}
        shl A 12
        or S A
        put S 0
        ld S 0 1
        and S 4095              ; the last twelve
        mov A S
        {fold}
        xor A 1
        shl S 1
        or S A
        put S 1
        set A 0                 ; first or second half
        get S 0
half:   set B 4096
bit:    if S & B one
        drive p0 0
        sleep 2400              ; 50 microseconds
        drive p0 Z
        goto pause
one:    drive p1 0
        sleep 2400
        drive p1 Z
pause:  loop 1 5                ; one bit every half a millisecond
        sleep 4096
        sleep 540
        shr B 1
        if B != 0 bit
        if A == 1 end
        set A 1
        get S 1
        goto half
end:    sleep 1
""", 1, {0: case.building, 1: case.card})]
