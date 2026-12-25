"""DMX512 from lighting desks: a break, a start code, then one byte for each lamp at 250,000 baud. p0."""
from evals.field.heard import Piece

STOP = "A break has no stop bits, and the decoder misses both"
STACK = [("uart", {"rx": 0}, {"baudrate": 250000, "stop_bits": 2}), ("dmx512", {}, {})]
PIECES = [Piece("USB stick, all lamps at 85", "dmx512/dmx4all_mini_usb_dmx/1mhz_all_85.sr", {"p0": 0}, 21.9, 38.8, {}, {"Frame error": (2, STOP)}),
          Piece("u-dmx, 0 to 255", "dmx512/u_dmx/u-dmx_0-255.sr", {"p0": 0}, 0, 60, {}, {
              "Frame error": (6, STOP), "Short BREAK period": (2, "This stick sends two breaks of 53 and 54 us, the standard asks for 88. The chip takes any break of more than 38")})]


def said(lines, piece):
    out = [("break",) if kind == "break" else int(text.split()[-1]) for kind, text in lines if kind in ("break", "startcode", "databyte")]
    return out[out.index(("break",)):]


def told(records, piece):
    out = [("break",) if kind == "start" else value for kind, value in records]
    return out[out.index(("break",)):]


def program(piece):
    return [("""
next:   wait p0 1
        wait p0 0
        when A
        add A 96
        samplet p0 A
        branch 1 next
        set S 0
        set B 8
bit:    add A 192
        samplet p0 A
        shr S 1
        branch 0 low
        or S 128
low:    sub B 1
        if B != 0 bit
        add A 192
        samplet p0 A
        branch 0 long
        host byte S
        goto next
long:   if S != 0 next          ; low for more than nine bits: a break
        host start
        goto next
""", 1)]
