"""PS/2: somebody types asdfgh on a keyboard. p0 clock, p1 data. The chip reads the data at each fall of the clock: start, eight bits, parity, stop."""
from evals.field.heard import Piece

STACK = [("ps2", {"clk": 0, "data": 1}, {})]
FILE = "ps2/keyboard/ps2_keyboard_asdfgh_no_inhibit.sr"
PIECES = [Piece("a pressed", FILE, {"p0": 0, "p1": 1}, 232, 236), Piece("a released, s pressed", FILE, {"p0": 0, "p1": 1}, 426, 458)]


def said(lines, piece):
    return [int(text.split(": ")[1], 16) if kind == "word" else text for kind, text in lines if kind in ("word", "parity-ok", "parity-err", "stop-bit", "stop-bit-err")]


def told(records, piece):
    out = []
    for _, v in records:
        data = f"{v >> 2 & 255:08b}"[::-1]
        out += [int(data, 2), "Parity OK" if (data.count("1") + (v >> 1 & 1)) % 2 else "wrong", "Stop bit" if v & 1 and not v >> 10 else "wrong"]
    return out


def program(piece):
    return [("""
next:   set S 0
        loop 3 11
        wait p0 0
        in p1
        wait p0 1
        host byte S
        goto next
""", 1)]
