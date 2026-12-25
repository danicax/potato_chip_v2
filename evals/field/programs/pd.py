"""USB Power Delivery, 300 kbit/s: how a charger and a laptop agree on a voltage, over one wire of the USB-C plug. p0.
The chip gets the header and the 32-bit objects. It works out the CRC-32 and the 4b5b code, and sends every bit with a change at its beginning, and a one
with another in the middle."""
from typing import NamedTuple
from zlib import crc32

from evals.field.grid import grid


class Case(NamedTuple):
    name: str
    header: int
    objects: list
    title: tuple
    meaning: list


WIRES = {"p0": "push-pull"}
REST = {"p0"}                   # low when nobody drives
STACK = [("usb_power_delivery", {"cc1": 0}, {})]
LEFT_OUT = {"sym"}
RATE = 270_000, 330_000         # what the standard allows
WIDTHS = {0: (grid(80, 2), grid(80, 2))}                      # half a bit, or a whole one
FIVE = [0b11110, 0b01001, 0b10100, 0b10101, 0b01010, 0b01011, 0b01110, 0b01111, 0b10010, 0b10011, 0b10110, 0b10111, 0b11010, 0b11011, 0b11100, 0b11101]
SYNC1, SYNC2, EOP, PREAMBLE, STOP = 0b11000, 0b10001, 0b01101, 19, 20


def header(kind, count, number, source):
    return kind | (0x120 if source else 0) | 2 << 6 | number << 9 | count << 12


def cases():
    return [Case("received well", header(1, 0, 0, False), [], ("snk", "(r3) SNK[0]: GOOD CRC"), []),
            Case("what the charger has", header(1, 3, 0, True), [1 << 27 | 1 << 25 | 100 << 10 | 300, 180 << 10 | 300, 400 << 10 | 225], ("src", "(r3) SRC[0]: SOURCE CAP"),
                 ["[1] [Fixed] 5V 3A (15W) [unconstrained] [dual_role_data]", "[2] [Fixed] 9V 3A (27W)", "[3] [Fixed] 20V 2.25A (45W)"]),
            Case("give me 9 volts", header(2, 1, 1, False), [2 << 28 | 1 << 24 | 300 << 10 | 300], ("snk", "(r3) SNK[1]: REQUEST"),
                 ["[1] (PDO #2) 3A (operating) / 3A (max) [no_suspend]"]),
            Case("it is there", header(6, 0, 7, True), [], ("src", "(r3) SRC[7]: PS RDY"), []),
            Case("seven objects", header(15, 7, 5, False), [0xFF008041, 0, 0xFFFFFFFF, 0x80000001, 0x12345678, 0x9ABCDEF0, 0x55AA00FF], ("snk", "(r3) SNK[5]: VDM"),
                 ["[1] ACK Disc Ident  SVID:ff00"] + [f"[{k}] VDO:{v:08x}" for k, v in enumerate((0, 0xFFFFFFFF, 0x80000001, 0x12345678, 0x9ABCDEF0, 0x55AA00FF), 2)])]


def halves(case):
    return [case.header] + [h for o in case.objects for h in (o & 0xFFFF, o >> 16)]


def limit(case):
    return 20_000 + 400 * len(halves(case)) + 160 * (64 + 5 * (4 + 4 * len(halves(case)) + 8 + 1)) + 60_000


def shown(case):
    out = [("preamble", "Preamble"), ("sop", "SOP"), ("header", f"H:{case.header:04x}"), case.title]
    for k, (o, text) in enumerate(zip(case.objects, case.meaning)):
        out += [("data", f"[{k}]{o:08x}"), ("payload", text)]
    return out + [("crc", f"CRC:{crc32(b''.join(h.to_bytes(2, 'little') for h in halves(case))):08x}"), ("eop", "EOP")]


def changes(code, bits=5):
    """Each bit as two halves: 1 where the wire changes. The first half lowest, and a one above the last"""
    return sum((1 | (code >> k & 1) << 1) << 2 * k for k in range(bits)) | 1 << 2 * bits


def program(case):
    # data: from 0 the changes for each symbol, from 24 header and objects in halves and room for the CRC, from 48 the symbols to send. Shared: 0 level, 1 to 4 counters
    table = [changes(c) for c in FIVE] + [changes(SYNC1), changes(SYNC2), changes(EOP), changes(0b1010, 4)]
    data = {**dict(enumerate(table)), **{24 + k: h for k, h in enumerate(halves(case))}, **{48 + k: PREAMBLE for k in range(16)}, 64: 16, 65: 16, 66: 16, 67: 17}
    return [(f"""
        drive p0 0
        set S 65535             ; CRC-32, low half in S, high half in A
        set A 65535
        set B 0
half:   put B 1
        ld B B 24
        xor S B
        set B 16
        put B 2
step:   mov B S
        and B 1
        put B 3                 ; the bit that falls out
        shr S 1
        mov B A
        shl B 15
        or S B
        shr A 1
        get B 3
        if B == 0 done
        set B 0x8320
        xor S B
        set B 0xEDB8
        xor A B
done:   get B 2
        sub B 1
        put B 2
        if B != 0 step
        get B 1
        add B 1
        if B != {len(halves(case))} half
        put B 1
        set B 65535
        xor S B
        xor A B
        get B 1
        st S B 24
        st A B 25
        add B 2
        put B 1
        set A 68                ; four symbols for each half, the lowest digit first
        set B 0
split:  put B 2
        ld S B 24
        loop 5 4
        mov B S
        and B 15
        st B A 0
        add A 1
        shr S 4
        get B 2
        add B 1
        get S 1
        if B != S split
        set S 18
        st S A 0
        set S {STOP}
        st S A 1
        now A
        add A 500
        set B 48
symbol: ld S B 0
        if S == {STOP} last
        add B 1
        put B 2
        ld S S 0
turn:   if S & 1 flip
        goto next
flip:   get B 0
        xor B 1
        put B 0
        if B == 1 up
        drivet p0 0 A
        goto next
up:     drivet p0 1 A
next:   add A 80
        shr S 1
        if S != 1 turn
        get B 2
        goto symbol
last:   get B 0                 ; one more change ends the last bit, then low, then let go
        if B == 1 low
        drivet p0 1 A
        add A 160
low:    drivet p0 0 A
        add A 100
        drivet p0 Z A
""", 1, data)]
