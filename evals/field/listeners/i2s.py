"""I2S: sound, 8,000 times a second 32 bits for left and right. p0 bit clock, p1 word select, p2 data."""
from evals.field.heard import Piece

STACK = [("i2s", {"sck": 0, "ws": 1, "sd": 2}, {})]
PIECES = [Piece("5 ms of sound", "i2s/2ch-32bit-8khz/2ch-32bit-8khz.sr", {"p0": 0, "p1": 1, "p2": 2}, 0, 5)]


def said(lines, piece):
    return [(kind, int(text.split(": ")[1], 16)) for kind, text in lines][2:]           # the chip waits for the second word for the left


def told(records, piece):
    out, high = [], None
    for kind, value in records:
        if kind == "byte":
            high = value
        else:
            out.append(("left" if kind == "start" else "right", high << 16 | value))
    return out


def program(piece):
    return [("""
        wait p1 0               ; begin with a whole word for the left
        wait p1 1
        wait p1 0
        wait p0 1
left:   set B 16                ; word select moves one bit before the word begins
l1:     wait p0 0
        wait p0 1
        in p2
        sub B 1
        if B != 0 l1
        host byte S
        loop 3 16
        wait p0 0
        wait p0 1
        in p2
        host start S
        set B 16
r1:     wait p0 0
        wait p0 1
        in p2
        sub B 1
        if B != 0 r1
        host byte S
        loop 3 16
        wait p0 0
        wait p0 1
        in p2
        host stop S
        goto left
""", 1)]
