"""RC-5: a universal remote control for a video recorder, as an infrared receiver gives it: low is light. p0. 14 bits of 1.78 ms, a change in the middle of each."""
from evals.field.heard import Piece

STACK = [("ir_rc5", {"ir": 0}, {})]
FILE = "ir/rc-5/hama_8in1/vcr_philips_0082_button{}_hold.sr"
PIECES = [Piece("key 1", FILE.format(1), {"p0": 1}, 118, 160), Piece("key 2", FILE.format(2), {"p0": 1}, 140, 170)]


def said(lines, piece):
    out = []
    for kind, text in lines:
        if kind in ("startbit2", "togglebit-0", "togglebit-1", "address", "command"):
            out.append(int(text.split(": ")[1].split(" ")[0]))
    return out


def told(records, piece):
    return [part for _, v in records for part in (v >> 12 & 1, v >> 11 & 1, v >> 6 & 31, v & 63)]


def program(piece):
    return [("""
idle:   wait p0 1
        wait p0 0               ; the middle of the first bit, which is always a one
        when A
        set B 21336             ; a quarter of a bit
        add A B
        until A
        set S 1
bit:    loop 2 3
        add A B
        until A
        add A B
        samplet p0 A            ; light in the second half is a one
        shl S 1
        branch 1 zero
        or S 1
zero:   set B 8192
        if S & B done
        set B 21336
        goto bit
done:   host byte S
        goto idle
""", 1)]
