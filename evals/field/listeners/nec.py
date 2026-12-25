"""NEC: a universal remote control for a TV, as an infrared receiver gives it: low is light. p0. The length of the darkness is the bit. A held key repeats a short code."""
from evals.field.heard import Piece

STACK = [("ir_nec", {"ir": 0}, {})]
PIECES = [Piece("mute, held", "ir/nec/hama_8in1/tv_matsui_0001/tv_matsui_0001_button_mute_hold_3x.sr", {"p0": 6}, 460, 600)]


def said(lines, piece):
    return ["repeat" if kind == "repeat-code" else int(text.split("0x")[1], 16) for kind, text in lines if kind in ("addr", "addr-inv", "cmd", "cmd-inv", "repeat-code")]


def told(records, piece):
    return [part for kind, v in records for part in (("repeat",) if kind == "stop" else (v & 255, v >> 8))]


def program(piece):
    return [("""
idle:   wait p0 1
        wait p0 0
        when A
        set B 24000             ; 0.5 ms
        loop 2 12
        add A B
        until A
        sample p0
        branch 1 idle           ; the start is 9 ms of light
        wait p0 1
        when A
        loop 2 5
        add A B
        until A
        sample p0
        branch 0 repeat         ; light again after 2.5 ms instead of 4.5
        wait p0 0
        set S 0
        put S 0
word:   set S 32768
bit:    wait p0 1
        when A
        set B 24000
        add A B
        until A
        add A B
        samplet p0 A            ; still dark after 1 ms: a one
        if S & 1 last
        shr S 1
        branch 0 zero
        set B 32768
        or S B
zero:   wait p0 0
        goto bit
last:   shr S 1
        branch 0 zero16
        set B 32768
        or S B
zero16: host byte S
        wait p0 0
        get A 0
        xor A 1
        put A 0
        if A == 1 word
        goto idle
repeat: host stop
        goto idle
""", 1)]
