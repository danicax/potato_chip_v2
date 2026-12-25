"""S13 firmware for repeatable faults. Pin times are measured in pad clocks.

Every operation follows an observed transition. The host can load the same
program at any phase of the 16-bit counter and need not time individual bits.
"""


def pulse(pin, delay, width):
    """Pull an open-drain line low exactly delay ticks after a trigger rise."""
    if pin not in ("scl", "sda") or not 6 <= delay <= 4098 or not 1 <= width <= 4097:
        raise ValueError("bad pulse pin, delay or width")
    gap = f"sleep {width - 1}" if width > 1 else ""
    return [f"""
again:  wait trigger 0
        wait trigger 1
        when A
        add A {delay - 3}
        drivet {pin} 0 A
        {gap}
        drive {pin} Z
        goto again
"""]


def stuck(clocks):
    """Simulate a hung SDA driver until the chosen recovery pulse ends."""
    if not 1 <= clocks <= 9:
        raise ValueError("choose one through nine recovery clocks")
    return [f"""
again:  wait trigger 0
        wait trigger 1
        drive sda 0
        loop 2 {clocks}
        wait scl 0
        wait scl 1
        wait scl 0
        drive sda Z
        goto again
"""]


def read_rom(serial, flip):
    """Single-drop 1-Wire Read ROM. Flip one bit of the first response only.

    The caller supplies the seven bytes before the CRC, in wire byte order.
    The code recognizes a long reset, issues presence, checks the 0x33
    command and waits for every read slot. A one is always a released pin.
    """
    if len(serial) != 7 or not 0 <= flip < 64:
        raise ValueError("expected seven bytes and a bit position in 0..63")
    crc = 0
    for byte in bytes(serial):
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8c if crc & 1 else 0)
    clean = bytes(serial) + bytes([crc])
    damaged = bytearray(clean)
    damaged[flip // 8] ^= 1 << (flip % 8)
    # A sentinel above each byte marks the end after eight shifts.
    data = {i: 256 + b for i, b in enumerate(bytes(damaged) + clean)}
    return [("""
idle:   wait dq 0
        when A
        set B 23039
        add A B
        waitt dq 1 A reset
        goto idle
reset:  wait dq 1
        when A
        add A 1207
        drivet dq 0 A
        add A 4095
        drivet dq Z A
        wait dq 1
        set S 0
        loop 6 8
        wait dq 0
        when A
        add A 960
        until A
        in dq
        wait dq 1
        if S != 204 idle
        get B 0
        set A 8
        put A 0
byte:   ld S B 0
        add B 1
bit:    wait dq 0
        when A
        add A 45
        if S & 1 one
        drivet dq 0 A
        add A 1000
        drivet dq Z A
one:    wait dq 1
        shr S 1
        if S != 1 bit
        if B & 7 byte
        goto idle
""", 1, data)]
