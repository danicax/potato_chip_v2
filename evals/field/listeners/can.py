"""CAN, 125 kbit/s, a bus at full load. p0 is what the transceiver says. The chip follows the edges, takes out the stuffed bits and sends the host eight bits at a
time. Six equal ones end a frame. The host finds the fields in the bits."""
from evals.field.heard import Piece

STACK = [("can", {"can_rx": 0}, {"nominal_bitrate": 125000})]
FILE = "can/microchip_mcp2515dm-bm/mcp2515dm-bm-125kbits_bus_load_{}percent.sr"
PIECES = [Piece("full load", FILE.format(100), {"p0": 2}, 3, 30), Piece("half load", FILE.format(50), {"p0": 2}, 182, 184)]
FIELDS = {"id": "Identifier", "ext-id": "Extended Identifier", "dlc": "Data length code", "data": "", "crc-sequence": "", "ack-slot": ""}


def said(lines, piece):
    """For each frame: identifier, the other 18 bits or None, data, checksum, confirmed"""
    out = []
    for kind, text in lines:
        value = text.split(": ")[-1].split(" ")[0]
        if kind == "id":
            out.append([int(value), None, b"", None, None])
        elif kind == "ext-id":
            out[-1][1] = int(value)
        elif kind == "data":
            out[-1][2] += bytes([int(value, 16)])
        elif kind == "crc-sequence":
            out[-1][3] = int(value, 16)
        elif kind == "ack-slot":
            out[-1][4] = value == "ACK"
        elif kind == "warning":
            out.append(text)
    return [f for f in out if isinstance(f, str) or f[4] is not None]         # the piece may end in a frame


def told(records, piece):
    out, bits = [], ""
    for kind, value in records:
        bits += bin(value)[3:]
        if kind == "error":
            out, bits = [*out, "error"], ""
        if kind != "stop":
            continue
        take = iter(bits)
        number = lambda count: int("".join(next(take) for _ in range(count)), 2)
        assert number(1) == 0
        first, remote, extended = number(11), number(1), number(1)
        rest = number(18) if extended else None
        number(3 if extended else 1)
        data = bytes(number(8) for _ in range(number(4)))
        crc = number(15)
        assert number(1) == 1
        out.append([first, rest, data, crc, number(1) == 0])
        bits = ""
    return out


def program(piece):
    return [("""
idle:   wait p0 1
        wait p0 0               ; the start of a frame
        when A
        sub A 96
        set S 1                 ; bits, the first one highest, under a one
        set B 0                 ; how many equal ones in a row
zero:   add A 384               ; the last bit was 0. Look at three quarters of the next
        samplet p0 A
        branch 1 up
        add B 1
        if B == 6 wrong
keep0:  shl S 1
        goto full
one:    add A 384               ; the last bit was 1
        samplet p0 A
        branch 0 down
        add B 1
        if B == 6 over
keep1:  shl S 1
        or S 1
full:   if S & 256 send
back:   branch 1 one
        goto zero
send:   host byte S
        set S 1
        goto back
up:     if B == 5 up5
        set B 1
        goto keep1
up5:    set B 1                 ; stuffed
        goto one
down:   edge A p0               ; every fall sets the time again
        add A 288
        if B == 5 down5
        set B 1
        goto keep0
down5:  set B 1
        goto zero
over:   host stop S
        goto idle
wrong:  host error S
        goto idle
""", 1)]
