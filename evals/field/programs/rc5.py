"""RC-5, the infrared remote control of Philips, 36 kHz: 14 bits, each 1.78 ms, as a change in the middle. p0 drives the LED.
sigrok sees what a receiver for 36 kHz would give."""
from typing import NamedTuple

from evals.field.grid import grid


class Case(NamedTuple):
    name: str
    toggle: int
    address: int
    command: int
    lines: list


WIRES = {"p0": "push-pull"}
STACK = [("ir_rc5", {"ir": 0}, {})]
LEFT_OUT = {"bit"}
CARRIER = 1333
WIDTHS = {0: (grid(42672, 2), grid(42672, 2))}                # 889 us, or two of them


def cases():
    return [Case("TV, standby", 0, 0, 12, ["Address: 0 (TV receiver 1)", "Command: 12 (Standby)"]),
            Case("CD, 53", 1, 20, 53, ["Address: 20 (Compact disc player)", "Command: 53 (Unknown)"]),
            Case("all ones", 1, 31, 63, ["Address: 31 (Telephone)", "Command: 63 (Unknown)"])]


def limit(case):
    return 1_400_000


def shown(case):
    return [("startbit1", "Startbit1: 1"), ("startbit2", "Startbit2: 1"), (f"togglebit-{case.toggle}", f"Togglebit: {case.toggle}"),
            ("address", case.lines[0]), ("command", case.lines[1])]


def program(case):
    burst = "loop 4 32\ndrive p0 1\nsleep 443\ndrive p0 0\nsleep 888"       # half a bit: 32 periods of 1,333 clocks
    pause = "loop 1 32\nsleep 1333"
    return [(f"""
        drive p0 0
        ld S 0 0                ; 1 1, toggle, address, command
        ld A 0 1
        shl A 11
        or S A
        ld A 0 2
        shl A 6
        or S A
        ld A 0 3
        or S A
        set B 8192
        sleep 2000
bit:    if S & B one
        {burst}
        {pause}
        goto next
one:    {pause}
        {burst}
next:   shr B 1
        if B != 0 bit
""", 1, {0: 3 << 12, 1: case.toggle, 2: case.address, 3: case.command})]
