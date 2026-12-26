"""Passive low-speed USB monitor for two independent G3 execution groups.

Use digital inputs after an external receiver. UIO0 is D-, UIO1 is D+.
Group 0 decodes NRZI and removes stuffing, group 1 measures SE0 duration.
Both lanes run on every clock. Neither program has a drive instruction.
"""
from chip import asm

# A schedules the center of the next bit. B packs the last polarity (16 = K)
# and the current run of ones. S starts with a sentinel above the high bit.
# Once the sentinel reaches bit 0 the byte above it is ready, LSB first.
DECODER = """
idle: wait dm 1
    wait dm 0
    when A
    add A 16
    samplet dm A
    branch 1 idle
    sample dp
    branch 0 idle
    ; Qualified K is the first zero of SYNC.
    set B 16
    set S 128
    add A 32
bit: samplet dm A
    branch 1 j
    sample dp
    branch 0 end
    if B & 16 same
    if B == 6 stuffk
    set B 16
    goto change
j:  sample dp
    branch 1 illegal
    if B >= 16 toj
same:
    if B == 6 missing
    if B == 22 missing
    add B 1
    shr S 1
    or S 256
    goto check
toj: if B == 22 stuffj
    set B 0
change:
    edge A dm
    add A 16
    shr S 1
check: if S & 1 emit
next: add A 32
    goto bit
emit: shr S 1
    host byte S
    set S 256
    goto next
stuffk: set B 16
    goto stuffed
stuffj: set B 0
stuffed:
    edge A dm
    add A 48
    goto bit
missing:
    host error 1
    and B 16
    goto next
illegal:
    ; DM was high. Keep the physical polarity so a following J cannot
    ; re-use an older edge as the origin of a new sample deadline.
    set B 0
    host error 2
    goto next
end:
    if B == 6 shortstuff
    if B == 22 shortstuff
    if S != 256 partial
done: host eop
    goto idle
shortstuff: host error 1
    goto done
partial: host error 3
    goto done
"""

# Independent of decoded bytes and of the decoder's phase. A short overlap of
# low inputs at a differential transition must not look like an end-of-packet.
# For either final polarity, the more recent falling edge starts SE0.
OBSERVER = """
idle: wait dm 1
    wait dm 0
    when A
    mov S A
    add S 16
    samplet dm S
    branch 1 idle
    sample dp
    branch 0 idle
    host start A
scan: sample dm
    branch 1 scan
    sample dp
    branch 1 scan
    sleep 12
    sample dm
    branch 1 scan
    sample dp
    branch 1 scan
    edge B dm
    edge A dp
    sub B A
    shr B 15
    if B != 0 dp_last
    edge A dm
dp_last:
    mov B A
    add B 100
    waitt dm 1 B held
    edge S dm
    sub S A
    host eop A S
    goto idle
held:
    host timeout A
    goto idle
"""


def image():
    return asm.image(["dm", "dp"], [DECODER, OBSERVER])


def residue(data, width, polynomial):
    """MSB-first remainder over the received body *including* the wire CRC."""
    mask = (1 << width) - 1
    state = mask
    for byte in data:
        for index in range(8):
            feedback = ((state >> (width-1)) ^ (byte >> index)) & 1
            state = ((state << 1) & mask) ^ (polynomial if feedback else 0)
    return state


def packet(raw):
    """Return a checked packet, never silently pass bytes from a damaged frame."""
    if len(raw) < 2 or raw[0] != 0x80:
        raise ValueError("sync")
    pid, body = raw[1], bytes(raw[2:])
    if (pid ^ (pid >> 4)) & 15 != 15:
        raise ValueError("PID")
    if pid == 0x69 and len(body) == 2:
        if residue(body, 5, 0x05) != 0x0c:
            raise ValueError("CRC5")
        field = int.from_bytes(body, "little")
        return ("IN", field & 127, (field >> 7) & 15)
    if pid == 0xc3 and 2 <= len(body) <= 10:
        if residue(body, 16, 0x8005) != 0x800d:
            raise ValueError("CRC16")
        return ("DATA0", body[:-2])
    if pid == 0xd2 and not body:
        return ("ACK",)
    raise ValueError("unsupported packet or length")


def decode(records):
    """Parse continuously drained host records. Report a fault per damaged packet.

    Yields (first K time, SE0 time, SE0 width, packet or None, fault or None).
    Marks are 16-bit synchronized chip clocks. A host that sees sticky loss or
    a lane fault must discard its capture before calling this decoder.
    """
    start = None
    raw = []
    ended = False
    error = None
    for kind, group, lane, _, values in records:
        if lane or not values:
            raise ValueError("bad record")
        if group == 1 and kind == 2 and start is None:
            start, = values
        elif start is None:
            raise ValueError("missing start")
        elif group == 0 and not ended:
            value, = values
            if kind == 1 and value <= 255:
                raw.append(value)
            elif kind == 5:
                error = error or {1:"stuff", 2:"SE1", 3:"partial"}.get(value, "unknown error")
            elif kind == 6:
                ended = True
            else:
                raise ValueError("bad decoder record")
        elif group == 1 and ended and kind in (4, 6):
            if kind == 4:
                stop, = values
                width = None
                error = "SE0 timeout"
            else:
                stop, width = values
                if not 60 <= width <= 68:
                    error = error or "SE0 width"
            decoded = None
            if not error:
                try:
                    decoded = packet(raw)
                except ValueError as exc:
                    error = str(exc)
            yield start, stop, width, decoded, error
            start, raw, ended, error = None, [], False, None
        else:
            raise ValueError("out of order records")
    if start is not None:
        raise ValueError("incomplete capture")
