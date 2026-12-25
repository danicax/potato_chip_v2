"""DALI: an interface of the maker Rako asks lamps for their state, and they answer. p0. 1,200 bits per second, each a change in the middle.
The chip looks at one and three quarters of each bit. Equal levels end a frame. Commands have 16 bits, answers 8."""
from evals.field.heard import Piece

STACK = [("dali", {"dali": 0}, {})]
PIECES = [Piece("two questions and answers", "dali/rako_rsrdali/rako_rsrdali_query_ballast.sr", {"p0": 0}, 15, 88)]


def said(lines, piece):
    out = []
    for kind, text in lines:
        if kind == "raw" and text.startswith("Raw data"):
            if out and isinstance(out[-1], int):
                out[-1] = (out[-1], int(text[-2:], 16))
            else:
                out.append(int(text[-2:], 16))
        elif kind == "raw" and text.startswith("Reply"):
            out.append(("answer", int(text[-2:], 16)))
    return out


def told(records, piece):
    return [(value >> 8 & 255, value & 255) if value >> 16 == 17 else ("answer", value & 255) if value >> 16 == 9 else (kind, value) for kind, value in records]


def program(piece):
    return [("""
idle:   wait p0 1
        wait p0 0
        when A
        set B 20000             ; half a bit
        sub A B
        set S 0
        put S 0
bit:    set B 30000             ; from the middle of the last bit
        add A B
        samplet p0 A
        set B 20000
        add A B
        branch 1 high
        samplet p0 A
        branch 0 over
        shl S 1
        or S 1
        goto count
high:   samplet p0 A
        branch 1 over
        shl S 1
count:  get B 0
        add B 1
        put B 0
        edge A p0               ; the change in the middle
        goto bit
over:   get B 0
        host byte S B
        goto idle
""", 1)]
