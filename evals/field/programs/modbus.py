"""Modbus RTU, 19,200 baud, even parity: requests to a machine in a factory. p0 goes to the RS-485 driver. The chip works out the parity bits and the CRC-16."""
from typing import NamedTuple

from evals.field.grid import grid, pulses


class Case(NamedTuple):
    name: str
    content: bytes
    lines: list


WIRES = {"p0": "push-pull"}
STACK = [("uart", {"tx": 0}, {"baudrate": 19200, "parity": "even"}), ("modbus", {}, {})]
LEFT_OUT = {"tx-start", "tx-data", "tx-data-bit", "tx-stop", "tx-parity-ok"}
AFTER = {0: (2500, "sigrok ends a byte before the parity and the stop bit")}
WIDTHS = {0: (grid(2500, 10), grid(2500, 10))}


def together(rows):
    """The guide to Modbus on serial lines, V1.02: at least 3.5 characters of 11 bits of rest before and behind a message, and at most 1.5 between two characters"""
    character = 11 * 2500
    quiet, end = 3.5 * character, next(t for t, r in enumerate(rows) if r[0])         # from here on somebody drives the wire
    first = True
    for at, level, _ in pulses(rows, 0):
        if level or not first and at < end - 1250:            # a change inside a character
            continue
        if first and at - end < quiet or not first and at - end > 1.5 * character:
            return f"{at - end} clocks of rest before the character at clock {at}"
        first, end = False, at + character
    return f"only {len(rows) - end} clocks of rest behind the message" if len(rows) - end < quiet else None


def cases():
    return [Case("read 3 registers", bytes([17, 3, 0, 0x6B, 0, 3]), [("cs-server-id", "Slave ID: 17"), ("cs-function", "Function 3: Read Holding Registers"),
                                                                    ("cs-address", "Start at address 0x6B / 30108"), ("cs-length", "Read 3 units of data")]),
            Case("switch on", bytes([247, 5, 0xFF, 0xFF, 0xFF, 0]), [("cs-server-id", "Slave ID: 247"), ("cs-function", "Function 5: Write Single Coil"),
                                                                     ("cs-address", "Address 0xFFFF / 75535"), ("cs-data", "Coil Value ON")]),
            Case("write 2 registers", bytes([1, 16, 0, 1, 0, 2, 4, 0, 10, 1, 2]),
                 [("cs-server-id", "Slave ID: 1"), ("cs-function", "Function 16: Write Multiple Registers"), ("cs-address", "Start at address 0x1 / 30002"),
                  ("cs-length", "Write 2 Registers"), ("cs-length", "Byte count: 4"), ("cs-data", "Value 0x0"), ("cs-data", "Value 0xA"), ("cs-data", "Value 0x1"), ("cs-data", "Value 0x2")]),
            Case("status to all", bytes([0, 7]), [("cs-server-id", "Broadcast message"), ("cs-function", "Function 7: Read Exception Status")])]


def limit(case):
    return 111_000 + 2500 * 11 * (len(case.content) + 2) + 100_000


def shown(case):
    return case.lines + [("cs-crc", "CRC correct")]


def program(case):
    # data: 0 how many bytes, from 1 the bytes, and behind them the CRC
    return [("""
        drive p0 1
        ld A 0 0
        put A 1
        set S 65535             ; the CRC
        set B 0
crc:    ld A B 1
        xor S A
        put B 2
        set A 0xA001
        set B 8
turn:   if S & 1 odd
        shr S 1
        goto turned
odd:    shr S 1
        xor S A
turned: sub B 1
        if B != 0 turn
        get B 2
        add B 1
        get A 1
        if B != A crc
        mov A S
        and A 255
        st A B 1                ; low byte first
        shr S 8
        st S B 2
        add B 2
        put B 1
        set A 20000
        until A
        set B 30000             ; 3.5 characters of rest before the message, so that everybody sees a new one
        loop 2 3
        add A B
        until A
        add A 1000
        set B 0
byte:   ld S B 1
        put B 2
        set B 0                 ; counts the ones
        or S 256                ; to see the end
        drivet p0 0 A
        add A 2500
bit:    if S & 1 one
        drivet p0 0 A
        goto sent
one:    drivet p0 1 A
        xor B 1
sent:   add A 2500
        shr S 1
        if S != 1 bit
        if B == 1 uneven
        drivet p0 0 A
        goto stop
uneven: drivet p0 1 A
stop:   add A 2500
        drivet p0 1 A
        add A 2500
        get B 2
        add B 1
        get S 1
        if B != S byte
""", 1, {0: len(case.content), **{1 + k: b for k, b in enumerate(case.content)}})]
