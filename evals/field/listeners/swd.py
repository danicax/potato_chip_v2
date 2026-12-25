"""SWD: a debug probe talks to an ARM microcontroller. p0 clock, p1 data. One group reads the requests, the answers and the data, whoever sends them.
Another looks for the 50 ones that start everything again."""
from evals.field.heard import Piece

STACK = [("swd", {"swclk": 0, "swdio": 1}, {})]
PIECES = [Piece("ST-Link says hello", "swd/stlink_openocd/init.sr", {"p0": 0, "p1": 1}, 1.08, 7.7)]
ACK = {4: "OK", 2: "WAIT", 1: "FAULT"}


def said(lines, piece):
    """[(read or write, answer, data)]"""
    out = []
    for kind, text in lines:
        if kind in ("read", "write"):
            out.append([kind, None, None])
        elif kind == "ack":
            out[-1][1] = text
        elif kind == "data":
            out[-1][2] = int(text, 16)
        elif kind != "enable":                              # the change from JTAG to SWD is only noise for the chip's program
            out.append((kind, text))
    return out


def told(records, piece):
    out = []
    for kind, value in records:
        if kind == "start":
            out.append(["read" if value >> 8 & 1 else "write", ACK.get(value & 7), None])
        elif kind == "byte":
            low_first = int(f"{value:016b}"[::-1], 2)
            out[-1][2] = low_first if out[-1][2] is None else out[-1][2] | low_first << 16
        elif kind == "stop":
            out.append(("reset", "LINERESET"))
    return out


def program(piece):
    # data: which eight bits are a request: 1, four bits, their parity, 0, 1
    table = {n: int(n & 0b10000011 == 0b10000001 and bin(n >> 2 & 31).count("1") % 2 == 0) for n in range(256)}
    reading = """
hunt:   set S 0
look:   wait p0 0
        wait p0 1
        in p1
        mov B S
        and B 255
        ld A B 0
        if A == 0 look          ; a stray one may come before a request, so it can begin at any bit
        mov A S
        shr A 8
        if A == 255 look        ; and the end of the many ones is not the beginning of one
        wait p0 0               ; a clock in which the wire changes hands
        wait p0 1
        loop 3 3                ; what the other side sends changes just after the rise, so it is read at the fall
        wait p0 0
        in p1
        wait p0 1
        mov B S
        host start B
        and S 7
        if S != 4 turn
        shr B 8
        if B & 1 read
        wait p0 0               ; the wire changes hands again
        wait p0 1
        loop 3 16
        wait p0 0
        wait p0 1
        in p1
        host byte S
        loop 3 16
        wait p0 0
        wait p0 1
        in p1
        host byte S
        goto turn               ; parity
read:   loop 3 16
        wait p0 0
        in p1
        wait p0 1
        host byte S
        loop 3 16
        wait p0 0
        in p1
        wait p0 1
        host byte S
turn:   wait p0 0
        wait p0 1
        goto hunt
"""
    reset = """
again:  set B 0                 ; 50 ones in a row start everything again
ones:   wait p0 0
        wait p0 1
        sample p1
        branch 0 zero
        add B 1
        goto ones
zero:   if B < 50 again
        host stop
        goto again
"""
    return [(reading, 1, table), (reset, 1)]
