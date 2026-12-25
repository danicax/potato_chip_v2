"""HDMI-CEC: a Sony TV and a Denon amplifier switch each other on. p0. The length of the low part is the bit: 0.6 ms is 1, 1.5 is 0, 3.7 is the start.
The chip gives its host ten bits at a time: the byte, whether it is the last one, and the level of the confirmation."""
from evals.field.heard import Piece

STACK = [("cec", {"cec": 0}, {})]
FILE = "cec/tv_sony_amp_denon_switch_on_seq.sr"
PIECES = [Piece("who is there?", FILE, {"p0": 3}, 1455, 1530), Piece("the amplifier refuses", FILE, {"p0": 3}, 1342, 1455)]


def said(lines, piece):
    """[[byte, last, level of the tenth bit]] and "start\""""
    out, everybody = [], False
    for kind, text in lines:
        if kind == "st":
            out.append("start")
        elif kind == "warning":
            out.append(text)
        elif kind == "byte":
            if out[-1] == "start":
                everybody = int(text, 16) & 15 == 15
            out.append([int(text, 16)])
        elif kind in ("eom-0", "eom-1"):
            out[-1].append(int(kind[-1]))
        elif kind in ("ack", "nack"):                       # to everybody, a high level means that nobody objects
            out[-1].append(int((kind == "ack") == everybody))
    return out


def told(records, piece):
    return ["start" if kind == "start" else [v >> 2 & 255, v >> 1 & 1, v & 1] for kind, v in records]


def program(piece):
    return [("""
        wait p0 1
next:   wait p0 0
        when A
        set B 25200             ; 0.525 ms
        add A B
        until A
        add A B
        samplet p0 A            ; after 1.05 ms
        branch 1 one
        add A B
        waitt p0 1 A still
        goto zero
still:  add A B
        waitt p0 1 A begin      ; low for 2.1 ms is no bit
zero:   shl S 1
        goto got
one:    shl S 1
        or S 1
got:    wait p0 1
        if S & 1024 full
        goto next
full:   host byte S
        set S 1
        goto next
begin:  host start
        wait p0 1
        set S 1
        goto next
""", 1)]
