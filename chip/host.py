"""What a host says to the chip, as bytes, for any board or test. A fast host sends (is it data?, byte) on every clock. A slow host sends one byte at each change of
uio[7], see the top of chip/rtl/tt_lanes.sv."""

CLEAR, START, SLOW, BEGIN, READ, STATUS = 0x01, 0x02, 0x03, 0x10, 0x60, 0x70


def load(image):
    """Stop what runs, send an image and start it."""
    return [(False, CLEAR), (False, BEGIN), *((True, b) for b in image), (False, START)]


def send(group, word):
    return [(True, group), (True, word & 255), (True, word >> 8)]


def share(register, word):
    return [(True, 0x10 + register), (True, word & 255), (True, word >> 8)]


def slow(talk):
    """The same talk for a slow host: a command has its top bit set."""
    return [b if is_data else 0x80 | b for is_data, b in talk]


def records(stream):
    """The records in the bytes that READ returned, up to the first 0 in place of a header: (kind from 1, group, lane, clock, values)."""
    out, i = [], 0
    while i < len(stream) and stream[i]:
        size = 7 if stream[i] & 0x80 else 5
        r = stream[i:i + size]
        if len(r) < size:
            break
        out.append((r[0] >> 4 & 7, r[0] >> 2 & 3, r[0] & 3, r[1] | r[2] << 8, tuple(r[k] | r[k + 1] << 8 for k in range(3, size, 2))))
        i += size
    return out


def in_order(records):
    """The same records in the order in which the lanes made them.

    The chip keeps the records of each group apart and hands out one from each group in turn. A host that reads more slowly than the lanes write can
    therefore get a later record of one group before an earlier one of another: a STOP before the last bytes, if one lane tells the bytes and a lane of
    another group the STOP (I-069). Records of one group always come in their order, and none is lost by this.

    The clock in a record has 16 bits and begins again after 65,536 clocks. So this is right only if fewer than 32,768 clocks lie between the making of
    the earliest and of the latest record given, about 0.7 ms at 48 MHz. From 32,768 on the order is not guaranteed: two records made at 100 and 32,868
    come out as 32,868, 100 if the one made at 100 arrives first, and in the right order if it arrives second. Below the limit, what counts is when the
    records were made, not how long they waited or in which order they arrive. Records with the same clock keep their order."""
    if not records:
        return []
    first = records[0][3]
    return sorted(records, key=lambda r: (r[3] - first + 0x8000) & 0xFFFF)
