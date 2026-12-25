"""Wiegand: a card at a door. p0 gets a short low pulse for each 0, p1 for each 1. 34 bits. Nothing for 10 ms ends a number."""
from evals.field.heard import Piece

STACK = [("wiegand", {"d0": 0, "d1": 1}, {})]
PIECES = [Piece("a card", "wiegand/36bit/wiegand-8a640910.sr", {"p0": 0, "p1": 1}, 615, 715)]


def said(lines, piece):
    return [text.split(" ")[-1] for kind, text in lines if kind == "state"]


def told(records, piece):
    out, bits = [], ""
    for kind, value in records:
        bits += bin(value)[3:]
        if kind == "stop":
            out, bits = [*out, bits], ""
    return out


def program(piece):
    return [("""
        set S 1
more:   set B 2400              ; times 200 clocks: 10 ms
look:   now A
        add A 100
        waitt p0 0 A no0
        shl S 1
        goto took
no0:    add A 100
        waitt p1 0 A no1
        shl S 1
        or S 1
took:   wait p0 1
        wait p1 1
        if S & 256 full
        goto more
full:   host byte S
        set S 1
        goto more
no1:    sub B 1
        if B != 0 look
        if S == 1 more          ; nothing yet
        host stop S
        set S 1
        goto more
""", 1)]
