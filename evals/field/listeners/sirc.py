"""SIRC: the remote control of a Sony Blu-ray player, as an infrared receiver gives it: low is light. p0. The length of the light is the bit."""
from evals.field.heard import Piece

STACK = [("ir_sirc", {"ir": 0}, {})]
PIECES = [Piece("key 2, twice", "ir/sirc/sirc-2.sr", {"p0": 0}, 0, 100)]


def said(lines, piece):
    return [int(text.split("0x")[1], 16) for kind, text in lines if kind in ("command", "address", "extended")]


def told(records, piece):
    out, bits = [], ""
    for kind, value in records:
        if kind == "byte":
            bits += f"{value:08b}"[::-1]
        elif bits:                                          # the rest: bits above the lowest one, which is only a mark
            bits += f"{value:08b}"[::-1][(value & -value).bit_length():]
            low_first = lambda part: int(part[::-1], 2)
            out += [low_first(bits[:7]), low_first(bits[7:12 if len(bits) != 15 else 15])] + ([low_first(bits[12:])] if len(bits) == 20 else [])
            bits = ""
    return out


def program(piece):
    return [("""
idle:   wait p0 0
        when A
        set B 28800             ; the start is light for 2.4 ms. Dark within 1.8 is something else
        add A B
        waitt p0 1 A still1
        goto idle
still1: add A B
        waitt p0 1 A still2
        goto idle
still2: add A B
        waitt p0 1 A still3
        goto idle
still3: wait p0 1
        set S 128
dark:   when A
        set B 24000
        add A B
        waitt p0 0 A more       ; no light for 1 ms: the end
        goto light
more:   add A B
        waitt p0 0 A over
light:  when A
        set B 21600
        add A B
        until A
        add A B                 ; still light after 0.9 ms?
        samplet p0 A
        if S & 1 eighth
        shr S 1
        branch 1 zero
        or S 128
zero:   wait p0 1
        goto dark
eighth: shr S 1
        branch 1 zero8
        or S 128
zero8:  host byte S
        set S 128
        wait p0 1
        goto dark
over:   host stop S
        goto idle
""", 1)]
