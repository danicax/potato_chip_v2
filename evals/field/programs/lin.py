"""LIN 2.x, 19,200 baud: a whole frame of the bus in cars. Break, sync byte, identifier with two parity bits, 1 to 8 bytes, checksum. p0 goes to the bus driver.
The chip gets the identifier and the bytes. It works out parity and checksum itself."""
from typing import NamedTuple

from evals.field.grid import grid, pulses


class Case(NamedTuple):
    name: str
    ident: int
    content: bytes


WIRES = {"p0": "push-pull"}
STACK = [("uart", {"rx": 0}, {"baudrate": 19200}), ("lin", {}, {})]
LEFT_OUT = {"rx-start", "rx-data", "rx-data-bit", "rx-stop", "rx-break", "rx-warning"}       # a break is no valid byte, so UART alone must complain
WIDTHS = {0: ([*grid(2500, 9, 0.005), (32500, 65000)], grid(2500, 9, 0.005))}           # the sender of the break may be off by half a percent, and the break has at least 13 bits


def together(rows):
    """LIN 2.2A. 2.3.1.1: behind the break the wire is high for at least one whole bit. 2.3.2: break, sync and identifier take at most 1.4 times their 34 bits"""
    (start, _, _), (_, _, rest), *more = pulses(rows, 0)
    if rest < 2500:
        return f"only {rest} clocks high behind the break"
    falls = [at for at, level, _ in more if not level]
    end = next(at for at in falls if at >= falls[0] + 9.5 * 2500) + 10 * 2500          # the byte behind the sync byte is the identifier
    return f"the header takes {end - start} clocks" if end - start > 1.4 * 34 * 2500 else None


def cases():
    return [Case("one byte", 0x10, b"\x00"), Case("two", 0x2A, b"\xff\xff"), Case("eight", 0x3F, bytes(range(0x11, 0x99, 0x11))),
            Case("diagnosis", 0x3C, b"\x01\x06\xb2\x00\xff\x7f\xff\xff"), Case("carry", 0x21, b"\xff\xa0\xff\xff")]


def limit(case):
    return 10_000 + 2500 * (14 + 10 * (len(case.content) + 3) + 25)


def shown(case):
    bit = lambda n: case.ident >> n & 1
    parity = (bit(0) ^ bit(1) ^ bit(2) ^ bit(4)) + 2 * (1 - (bit(1) ^ bit(3) ^ bit(4) ^ bit(5)))
    total = sum(case.content) + (0 if case.ident in (0x3C, 0x3D) else case.ident | parity << 6)
    while total > 255:
        total = total % 256 + total // 256
    return [("control", "Break condition"), ("data", "Sync"), ("data", f"ID: {case.ident:02X} Parity: {parity} (ok)")] + \
           [("data", f"Data: 0x{b:02X}") for b in case.content] + [("data", f"Checksum: 0x{255 - total:02X}")]


def program(case):
    # data: 0 identifier, 1 how many bytes, 2 sync, 3 identifier with parity, from 4 the bytes and behind them the checksum
    return [("""
        drive p0 1
        ld S 0 0
        mov A S                 ; first parity bit: bits 0, 1, 2 and 4
        shr S 1
        xor A S
        shr S 1
        xor A S
        shr S 2
        xor A S
        and A 1
        shl A 6
        ld S 0 0
        or A S
        shr S 1                 ; second: bits 1, 3, 4 and 5, the other way round
        mov B S
        shr S 2
        xor B S
        shr S 1
        xor B S
        shr S 1
        xor B S
        xor B 1
        and B 1
        shl B 7
        or A B
        st A 0 3
        set S 0                 ; the sum
        ld B 0 0
        if B == 60 old          ; these two leave the identifier out
        if B == 61 old
        mov S A
old:    ld A 0 1
        put A 1
        set B 0
sum:    ld A B 4
        add S A
        add B 1
        get A 1
        if B != A sum
        mov A S                 ; add what went over 8 bits, twice
        shr A 8
        and S 255
        add S A
        mov A S
        shr A 8
        add S A
        and S 255
        xor S 255
        st S B 4
        add B 3
        put B 1                 ; how many bytes to send
        set A 3000
        drivet p0 0 A           ; break: 13 bits
        set S 32500
        add A S
        drivet p0 1 A
        add A 2500
        set B 0
byte:   ld S B 2
        shl S 1                 ; start bit 0
        or S 0x600              ; stop bit 1, and a one to see the end
bit:    if S & 1 one
        drivet p0 0 A
        goto sent
one:    drivet p0 1 A
sent:   add A 2500
        shr S 1
        if S != 1 bit
        add B 1
        get S 1
        if B != S byte
""", 1, {0: case.ident, 1: len(case.content), 2: 0x55, **{4 + k: b for k, b in enumerate(case.content)}})]
