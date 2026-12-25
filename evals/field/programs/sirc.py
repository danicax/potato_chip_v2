"""SIRC, the infrared remote control of Sony, 40 kHz, with 12, 15 or 20 bits. The length of the light is the bit. p0 drives the LED.
sigrok sees what a receiver for 40 kHz would give."""
from typing import NamedTuple

from evals.field.grid import grid


class Case(NamedTuple):
    name: str
    bits: int
    command: int
    address: int
    extra: int
    remote: str


WIRES = {"p0": "push-pull"}
STACK = [("ir_sirc", {"ir": 0}, {})]
LEFT_OUT = {"bit", "agc", "pause"}
CARRIER = 1200
WIDTHS = {0: ([w for k, w in enumerate(grid(28800, 4)) if k != 2], grid(28800, 1))}      # light for 0.6, 1.2 or 2.4 ms, dark for 0.6


def cases():
    return [Case("TV, power", 12, 0x15, 0x01, 0, "TV: Power"), Case("TV extra, return", 15, 0x23, 0x97, 0, "TV ExtraReturn"),
            Case("DVD, play", 20, 0x32, 0x1A, 0x49, "DVD: Play"), Case("all ones", 20, 0x7F, 0x1F, 0xFF, "Unknown Device: Unknown")]


def limit(case):
    ones = sum(bin(v).count("1") for v in (case.command, case.address, case.extra))
    return 250_000 + 28_900 * (2 * case.bits + ones)            # the decoder needs some darkness behind the last bit


def shown(case):
    return [("start", "Start"), ("command", f"Command: 0x{case.command:02X}"), ("address", f"Address: 0x{case.address:02X}")] + \
           [("extended", f"Extended: 0x{case.extra:02X}")] * (case.bits == 20) + [("remote", case.remote)]


def program(case):
    light = lambda periods: f"loop 4 {periods}\ndrive p0 1\nsleep 399\ndrive p0 0\nsleep 799"
    dark = "loop 1 24\nsleep 1200"                  # 0.6 ms
    return [(f"""
        drive p0 0
        ld S 0 1                ; address above the seven bits of the command
        shl S 7
        ld A 0 0
        or S A
        ld A 0 2                ; a one above the last bit
        or S A
        sleep 2000
        {light(96)}
        {dark}
bit:    if S & 1 one
        goto short
one:    {light(24)}
short:  {light(24)}
        {dark}
        shr S 1
        if S != 1 bit
        ld S 0 3                ; with 20 bits, eight more
        set A 0
        st A 0 3
        if S != 0 bit
""", 1, {0: case.command, 1: case.address, 2: 1 << (15 if case.bits == 15 else 12), 3: case.extra | 256 if case.bits == 20 else 0})]
