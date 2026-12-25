"""I2S, 46.9 kHz, stereo, 16 bits: sound to a digital amplifier. p0 bit clock, p1 word select, p2 data.
One group makes the clock, 32 chip clocks per bit and exact, and tells the other when it falls for the first time."""
from typing import NamedTuple

from evals.field.grid import clocked


class Case(NamedTuple):
    name: str
    words: list


WIRES = {"p0": "push-pull", "p1": "push-pull", "p2": "push-pull"}
STACK = [("i2s", {"sck": 0, "ws": 1, "sd": 2}, {})]
LEFT_OUT = set()
AFTER = {0: (32, "the clock finishes the bit"), 2: (16, "the data goes back to 0 when the clock falls")}


def together(rows):
    """UM11732: the clock is high and low for at least 0.35 of its period of 32, and word select and data stand at least 0.2 of it before it rises"""
    return clocked(rows, 0, 11.2, 11.2, (32, 32), {1: (6.4, 0), 2: (6.4, 0)})


def cases():
    return [Case("edges", [0x8000, 0x0001, 0xFFFF, 0x0000]), Case("patterns", [0xAAAA, 0x5555, 0x1234, 0xFEDC, 0x7FFF, 0x8001]),
            Case("a tone", [0, 0, 23170, 42366, 32767, 32769, 23170, 42366, 0, 0, 42366, 23170])]


def limit(case):
    return 400 + 32 * (16 * len(case.words) + 4)


def shown(case):
    return [(("left", "right")[k % 2], f"{('Left', 'Right')[k % 2]} channel: {w:08x}") for k, w in enumerate(case.words)]


def program(case):
    sound = """
        drive p1 1
        drive p2 0
start:  get A 1                 ; when the clock falls for the first time. Not watched on the wire, since pads and cables would come in between
        if A == 0 start
        drivet p1 0 A           ; word select moves one bit before its word
        mov B 0
word:   put B 2
        ld S B 1
        set B 32768
bit:    add A 32
        if S & B one
        drivet p2 0 A           ; data moves when the clock falls
        goto last
one:    drivet p2 1 A
last:   shr B 1
        if B != 0 bit
        get B 2
        add B 1                 ; with the last bit, word select already shows the next word
        if B & 1 right
        drive p1 0
        goto more
right:  drive p1 1
more:   ld S 0 0
        if S != B word
        add A 32
        drivet p2 0 A
"""
    clock = f"drive p0 0\nnow A\nadd A 120\nput A 1\nsleep 100\nloop 2 {16 * len(case.words) + 3}\ndrive p0 1 @16\ndrive p0 0 @16"
    return [(sound, 1, {0: len(case.words), **{1 + k: w for k, w in enumerate(case.words)}}), (clock, 1)]
