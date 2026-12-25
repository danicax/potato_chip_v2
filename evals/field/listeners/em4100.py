"""EM4100: a key fob and a card at a 125 kHz reader. p0 is what the reader's amplifier gives. 64 bits of 512 us, a change in the middle of each.
A long rest shows where the middle is, so the chip cannot read a round that has begun before. The chip then looks for nine ones, checks the parity of each row, and tells its host the ten digits and the parity bits of the columns."""
from evals.field.heard import Piece

STACK = [("em4100", {"data": 0}, {})]
PIECES = [Piece("key fob", "rfid/em4100/rdm630/em4100_01092ade55_keyfob.sr", {"p0": 2}, 5, 102),
          Piece("card", "rfid/em4100/rdm630/em4100_010784f221_card.sr", {"p0": 2}, 100, 175)]


def said(lines, piece):
    return [text.split(" ")[-1] for kind, text in lines if kind == "tag"]


def told(records, piece):
    out = []
    for kind, value in records:
        if kind == "start":
            out.append("")
        elif kind == "byte":
            out[-1] += f"{value:X}"
    return [tag for tag in out if len(tag) == 10]          # the piece may end in one


def program(piece):
    # shared 0: how many ones in a row, or which row. S: the bits of the row
    return [("""
sync:   change p0               ; find a rest of more than 380 us. The change behind it is the middle of a bit
        when A
        set B 18432
        add A B
        sample p0
        branch 1 high
        waitt p0 1 A long
        goto sync
high:   waitt p0 0 A long
        goto sync
long:   change p0
        when A
        sample p0
        set S 0
        put S 0
        set S 1
bit:    set B 18432             ; three quarters of a bit after the last middle: the level before the next
        add A B
        samplet p0 A
        branch 1 fall
        shl S 1                 ; it will rise: a zero
        set B 12288
        add A B
        waitt p0 1 A sync
        goto got
fall:   shl S 1                 ; and this is a one
        or S 1
        set B 12288
        add A B
        waitt p0 0 A sync
got:    when A
        get B 0
        if B >= 16 row
        if S & 1 count          ; the header: nine ones
        set B 0
        put B 0
        goto bit
count:  add B 1
        put B 0
        if B != 9 bit
        host start
        set B 16
        put B 0
        set S 1
        goto bit
row:    if S & 32 five
        goto bit
five:   if B == 26 columns
        put S 1
        mov B S                 ; parity over five bits, with the one above them
        shr B 4
        xor S B
        mov B S
        shr B 2
        xor S B
        mov B S
        shr B 1
        xor S B
        if S & 1 right          ; odd together with the one on top
        host error S
        goto again
right:  get S 1
        shr S 1
        and S 15
        host byte S
        get B 0
        add B 1
        put B 0
        set S 1
        goto bit
columns: host stop S
again:  set B 0
        put B 0
        set S 1
        goto bit
""", 1)]
