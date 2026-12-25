"""USB low speed, 1.5 Mbit/s: what a computer sends to a mouse or a keyboard. p0 D+, p1 D-.
The chip gets the bytes. It works out CRC-5 and CRC-16, stuffs a zero after six ones, sends a zero as a change and a one as none, and ends each packet with
two bits of both wires low. Two groups run the same program, one for each wire, so that both wires change on the same clock."""
from typing import NamedTuple

from evals.field.grid import runs


class Case(NamedTuple):
    name: str
    packets: list               # (name, address, endpoint), (name, bytes) or (name,)


WIRES = {"p0": "push-pull", "p1": "push-pull"}
STACK = [("usb_signalling", {"dp": 0, "dm": 1}, {"signalling": "low-speed"}), ("usb_packet", {}, {"signalling": "low-speed"})]
LEFT_OUT = {"bit", "sym-j", "sym-k", "sym-se0"}
PID = {"OUT": 0xE1, "IN": 0x69, "SETUP": 0x2D, "DATA0": 0xC3, "DATA1": 0x4B, "ACK": 0xD2, "NAK": 0x5A}


def together(rows):
    """Both wires at once. USB 2.0, table 7-10: at the end of a packet both are low for 1.25 to 1.5 us. Never both high. At most seven bits of 32 clocks without a change,
    and only the state of rest, p1 high, may last longer. Before the first packet nobody drives them"""
    found = runs(rows, 0, 1)
    first = next(k for k, (_, levels, _) in enumerate(found) if levels == (0, 1))
    for at, levels, clocks in found[first + 1:-1]:
        bits = clocks % 32 == 0 and clocks <= 7 * 32
        if not (60 <= clocks <= 72 if levels == (0, 0) else bits or clocks >= 256 if levels == (0, 1) else bits and levels == (1, 0)):
            return f"p0 and p1 stay {levels} for {clocks} clocks, from clock {at}"
    return None if found[-1][1] == (0, 1) else "no rest at the end"


def cases():
    return [Case("give it an address", [("SETUP", 0, 0), ("DATA0", bytes([0, 5, 42, 0, 0, 0, 0, 0]))]),
            Case("ask for its name", [("SETUP", 42, 0), ("DATA0", bytes([0x80, 6, 0, 1, 0, 0, 18, 0])), ("IN", 42, 0)]),
            Case("stuffing", [("OUT", 127, 15), ("DATA1", b"\xff\xff\xff\xff\x7f\xfc\x3f\xff")]),
            Case("short ones", [("ACK",), ("NAK",), ("DATA1", b""), ("DATA0", b"\x00"), ("IN", 1, 1)]),
            # with these the check ends in six ones, so a zero is stuffed behind the last bit
            Case("ones at the end", [("DATA0", ones_at_the_end()), ("ACK",)])]


def rest(bits, polynomial, width):
    """The check as USB defines it: first bit first, the register starts with ones, and the result is inverted. Returns its bits in the order of the wire."""
    register = [1] * width
    for bit in bits:
        out = register.pop(0) ^ bit
        register.append(0)
        register = [r ^ (out & polynomial >> width - 1 - k) & 1 for k, r in enumerate(register)]
    return [1 - r for r in register]


def low_first(value, count):
    return [value >> k & 1 for k in range(count)]


def content(packet):
    """The bits behind the PID, first one first, without the check"""
    return [] if len(packet) == 1 else low_first(packet[1] | packet[2] << 7, 11) if len(packet) == 3 else [b for byte in packet[1] for b in low_first(byte, 8)]


def crc(packet):
    bits = rest(content(packet), *((0b00101, 5) if len(packet) == 3 else (0x8005, 16)))
    return sum(b << k for k, b in enumerate(bits))


def stuffed(packet):
    """How many zeros must be stuffed: one after every six ones in a row, also behind the last bit of the packet. sigrok shows them but does not miss that last one."""
    bits = low_first(0x80, 8) + low_first(PID[packet[0]], 8) + content(packet) + (low_first(crc(packet), 5 if len(packet) == 3 else 16) if len(packet) > 1 else [])
    count = row = 0
    for b in bits:
        row = row + 1 if b else 0
        if row == 6:
            count, row = count + 1, 0
    return count


def ones_at_the_end():
    return next(bytes([a, b]) for a in range(256) for b in range(256) if crc(("DATA0", bytes([a, b]))) >> 9 == 0b1111110)


def limit(case):
    return 6000 + sum(32 * (60 + 10 * len(p[1]) if len(p) == 2 else 60) + 2500 for p in case.packets)


def shown(case):
    out = []
    for p in case.packets:
        out += [("sop", "SOP"), *[("stuffbit", "Stuff bit: 0")] * stuffed(p), ("sync-ok", "SYNC: 00000001"), ("pid", f"PID: {p[0]}")]
        if len(p) == 3:
            out += [("addr", f"Address: {p[1]}"), ("ep", f"Endpoint: {p[2]}"), ("crc5-ok", f"CRC5: 0x{crc(p):02X}"), (f"packet-{p[0].lower()}", f"{p[0]} ADDR {p[1]} EP {p[2]}")]
        elif len(p) == 2:
            out += [("data", f"Databyte: {b:02X}") for b in p[1]] + [("crc16-ok", f"CRC16: 0x{crc(p):04X}"), (f"packet-{p[0].lower()}", f"{p[0]} [" + "".join(f" {b:02X}" for b in p[1]) + " ]")]
        else:
            out.append((f"packet-{p[0].lower()}", p[0]))
        out.append(("eop", "EOP"))
    return out


def program(case):
    # data, for each packet: the kind (1 short, 2 address, 3 bytes), then the sync byte, the PID, what follows, room for the check, and a 0. Bytes have a one above
    # their top bit, to see where they end. An address is one word of 11 bits, and a free one behind it. Another 0 ends the list
    data = []
    for p in case.packets:
        data += [1 + (len(p) == 3) + 2 * (len(p) == 2), 0x180, 0x100 | PID[p[0]]]
        data += [p[1] | p[2] << 7, 0, 0] if len(p) == 3 else [0x100 | b for b in p[1]] + [0, 0, 0] if len(p) == 2 else [0]

    def wire(pin, idle, shared):
        level, rest_of_byte, at = range(shared, shared + 3)
        return f"""
        drive {pin} {idle}
packet: get B {at}
        ld A B 0
        add B 1
        put B {at}
        if A == 0 end
        if A == 1 send
        add B 2
        if A == 3 many
        ld A B 0                ; CRC-5 over 11 bits
        put A {rest_of_byte}
        xor A 31
        set S 11
five:   if A & 1 five1
        shr A 1
        goto five0
five1:  shr A 1
        xor A 20
five0:  sub S 1
        if S != 0 five
        xor A 31
        shl A 11
        get S {rest_of_byte}
        or A S
        goto store
many:   set A 65535             ; CRC-16 over the bytes
next:   ld S B 0
        if S == 0 ready
        add B 1
        put B {rest_of_byte}
        and S 255
        xor A S
        set B 8
        set S 0xA001
turn:   if A & 1 odd
        shr A 1
        goto turned
odd:    shr A 1
        xor A S
turned: sub B 1
        if B != 0 turn
        get B {rest_of_byte}
        goto next
ready:  set S 65535
        xor A S
store:  mov S A
        and S 255
        or S 256
        st S B 0
        shr A 8
        or A 256
        st A B 1
send:   set S {idle}
        put S {level}
        now A
        add A 1000
        set B 0                 ; ones in a row
        get S {at}
load:   ld S S 0
        put S {rest_of_byte}
        if S == 0 over
bit:    add A 32
        if S & 1 one
flip:   set B 0                 ; a zero is a change
        get S {level}
        xor S 1
        put S {level}
        if S == 1 high
        drivet {pin} 0 A
        goto sent
high:   drivet {pin} 1 A
        goto sent
one:    add B 1
sent:   if B == 6 stuff
        get S {rest_of_byte}
        shr S 1
        put S {rest_of_byte}
        if S != 1 bit
        get S {at}
        add S 1
        put S {at}
        goto load
stuff:  add A 32
        goto flip
over:   add A 32
        drivet {pin} 0 A        ; both wires low for two bits
        add A 64
        drivet {pin} {idle} A
        get B {at}
        add B 1
        put B {at}
        goto packet
end:    sleep 1
"""
    table = dict(enumerate(data + [0]))
    return [(wire("p0", 0, 0), 1, table), (wire("p1", 1, 4), 1, dict(table))]
