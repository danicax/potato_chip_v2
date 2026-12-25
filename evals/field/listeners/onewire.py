"""1-Wire: a computer looks for the thermometers and buttons on a wire. p0. The chip reports every reset, whether somebody answered, and all bits, eight at a time."""
from evals.field.heard import Piece

STACK = [("onewire_link", {"owr": 0}, {})]
PIECES = [Piece("owdir, two devices", "onewire/owfs/owdir.sr", {"p0": 0}, 0, 59.6)]


def said(lines, piece):
    """[(answered, bits)]"""
    out = []
    for kind, text in lines:
        if kind == "presence":
            out.append([text.endswith("true"), ""])
        elif kind == "bit" and out:
            out[-1][1] += text[-1]
    if out:                                                 # the chip sends whole bytes, so the last bits of the piece may be missing
        out[-1][1] = out[-1][1][:len(out[-1][1]) // 8 * 8]
    return out


def told(records, piece):
    out = []
    for kind, value in records:
        if kind == "start":
            out.append([value == 0, ""])
        elif out and kind == "byte":
            out[-1][1] += f"{value:08b}"[::-1]
        elif out:
            out[-1][1] += f"{value:08b}"[::-1][(value & -value).bit_length():]
    return out


def program(piece):
    return [("""
        set S 128
slot:   wait p0 1
        wait p0 0
        when A
        add A 720               ; 15 us
        samplet p0 A
        branch 1 bit
        set B 10800
        add A B
        waitt p0 1 A reset      ; low for 240 us is no bit
bit:    if S & 1 eighth
        shr S 1
        branch 0 slot
        or S 128
        goto slot
eighth: shr S 1
        branch 0 zero8
        or S 128
zero8:  host byte S
        set S 128
        goto slot
reset:  host stop S
        wait p0 1
        when A
        add A 3360              ; 70 us later a device holds the wire low
        samplet p0 A
        set S 128
        branch 0 here
        host start 1
        goto slot
here:   host start 0
        goto slot
""", 1)]
