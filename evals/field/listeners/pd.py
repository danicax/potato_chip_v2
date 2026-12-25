"""USB Power Delivery: chargers say what they can, and laptops choose. p0 is the CC wire. 300 kbit/s, a change at the start of every bit, and a second one in the middle of a one.
The chip measures from change to change, finds the start in the preamble, and turns five bits into a digit with a table."""
import re

from evals.field.heard import Piece
from evals.field.programs.pd import FIVE

STACK = [("usb_power_delivery", {"cc1": 0}, {})]
PIECES = [Piece("an Apple charger", "usb_power_delivery/macbook_2015/apple_power_brick.sr", {"p0": 0}, 17, 30),
          Piece("a 45 W charger and a ThinkPad", "usb_power_delivery/thinkpad_yoga_370/thinkpad_yoga_370-aukey_45w.sr", {"p0": 1}, 13, 22)]


def said(lines, piece):
    """For each message: its 16-bit halves from the header to the CRC"""
    out = []
    for kind, text in lines:
        if kind == "header":
            out.append([int(text[2:], 16)])
        elif kind in ("data", "crc"):
            word = int(re.split(r"[\]:]", text)[1], 16)
            out[-1] += [word & 0xFFFF, word >> 16]
        elif kind == "eop":
            out[-1].append("end")
        elif kind == "warning":
            out.append(text)
    return out


def told(records, piece):
    out = []
    for kind, value in records:
        if kind == "start":
            out.append([])
        else:
            out[-1].append("end" if kind == "stop" else value if kind == "byte" else kind)
    return out


def program(piece):
    # data: for each five bits, the first one highest, the digit, 32 for the end, 64 for something else
    table = dict.fromkeys(range(32), 64)
    turned = lambda code: int(f"{code:05b}"[::-1], 2)
    table |= {turned(code): digit for digit, code in enumerate(FIVE)} | {turned(0b01101): 32}
    # S: bits. Shared 0: 0 before the start, then how many digits. 1: the digits
    return [("""
rest:   set S 0
        put S 0
        change p0
        when A
low:    wait p0 1               ; not a bit yet: only a place to begin from
        when A
high:   add A 120               ; p0 rose at the start of a bit
        samplet p0 A
        branch 0 hone
        shl S 1
        add A 150
        waitt p0 0 A rest
        when A
        goto tookl
hone:   shl S 1
        or S 1
        add A 150
        waitt p0 1 A rest
        when A
tookh:  set B 1
        goto took
tookl:  set B 0
took:   put B 2                 ; the level now
        get B 0
        if B != 0 inside
        set B 0x8C71            ; 00011 00011 00011 10001 without the first four bits
        if S == B begin
        goto next
begin:  host start
        set B 1
        put B 0
        set S 1
        goto next
inside: if S & 32 five
        goto next
five:   and S 31
        ld S S 0
        if S >= 32 other
        get B 1                 ; the lowest digit comes first
        shr B 4
        shl S 12
        or B S
        put B 1
        get S 0
        if S == 4 word
        add S 1
        put S 0
        set S 1
        goto next
word:   host byte B
        set S 1
        put S 0
        goto next
other:  if S == 32 finish
        host error S
        goto clear
finish: host stop
clear:  set S 0
        put S 0
next:   get B 2
        if B == 1 high
fall:   add A 120               ; p0 fell at the start of a bit
        samplet p0 A
        branch 1 lone
        shl S 1
        add A 150
        waitt p0 1 A rest
        when A
        goto tookh
lone:   shl S 1
        or S 1
        add A 150
        waitt p0 0 A rest
        when A
        goto tookl
""", 1, table)]
