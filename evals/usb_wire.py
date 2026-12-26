# Independent packet stimulus by Claude Code, reviewed against the V2 receiver.
"""USB low-speed passive-monitor stimulus: logic-level packets, one symbol per bit.

Each list item is one bit time (1/1.5 MHz, about 667 ns), as (DM, DP):
'J' = (1, 0) idle, 'K' = (0, 1), 'Z' = SE0 = (0, 0). No analogue PHY, skew or jitter.

Tricky boundaries:
* No leading idle is emitted: drive J first, or the first SYNC edge (J->K) is lost.
* Stuffing starts at SYNC, whose final 1 counts as the first 1 of a run.
* The DATA0 PID ends in 1,1, so a payload starting 0x?F stuffs after only four
  payload bits. Runs also cross the payload/CRC and CRC-low/CRC-high boundaries.
* CRC16 covers unstuffed payload only: not SYNC, PID or stuff bits. An empty
  payload is legal and has CRC 0x0000.
* Payload FA needs exactly one stuff bit, after the last CRC bit and before SE0.
* omit_stuff drops the first stuff bit; later ones keep their normal positions.
  The symptom depends on what follows the six 1s:
    FF: more 1s follow, giving a true run of seven or more.
    0F: a data 0 follows and is taken as the stuff bit, so the packet is one bit short.
    FA: SE0 follows directly, so no seventh 1 ever appears.
* bad_crc flips CRC bit 0 before stuffing, so stuff positions may move.
* bad_pid flips one check bit (C3 -> D3); type nibble, final 1,1 and CRC stay valid.
* The line may be J or K when SE0 begins. Do not assume an edge on a given wire.
* Low speed limits data packets to 8 bytes; longer payloads are allowed here so
  that monitor overrun can be tested.
"""

SYNC, DATA0, IN, ACK = 0x80, 0xC3, 0x69, 0xD2  # PID bytes include the check nibble


def _bits(data: bytes) -> list[int]:
    return [byte >> i & 1 for byte in data for i in range(8)]


def _crc(bits: list[int], width: int, poly: int) -> int:
    """Reflected CRC with all-ones preset and complemented result."""
    mask = reg = (1 << width) - 1
    for bit in bits:
        reg = reg >> 1 ^ (poly if (reg ^ bit) & 1 else 0)
    return reg ^ mask


def _line(body: bytes, omit_stuff: bool = False) -> list[str]:
    """Add SYNC to body (PID onward), bit-stuff, NRZI-encode from J, append EOP."""
    stuffed, ones, omit = [], 0, omit_stuff
    for bit in _bits(bytes([SYNC]) + body):
        stuffed.append(bit)
        ones = ones + 1 if bit else 0
        if ones == 6:  # may be the last bit: a stuff bit is still required before EOP
            if not omit:
                stuffed.append(0)
            omit, ones = False, 0
    if omit:
        raise ValueError("packet has no stuff bit to omit")
    line, level = [], "J"
    for bit in stuffed:
        if not bit:
            level = "K" if level == "J" else "J"
        line.append(level)
    return line + ["Z", "Z", "J"]


def wire(payload: bytes, *, bad_crc: bool = False, bad_pid: bool = False,
         omit_stuff: bool = False) -> list[str]:
    """DATA0 packet, optionally with injected faults."""
    crc = _crc(_bits(payload), 16, 0xA001) ^ (0x0001 if bad_crc else 0)
    pid = DATA0 ^ (0x10 if bad_pid else 0)
    return _line(bytes([pid]) + payload + crc.to_bytes(2, "little"), omit_stuff)


def token(address: int, endpoint: int) -> list[str]:
    """Valid IN token."""
    if not (0 <= address <= 127 and 0 <= endpoint <= 15):
        raise ValueError("address must be 0..127 and endpoint 0..15")
    field = address | endpoint << 7
    crc = _crc([field >> i & 1 for i in range(11)], 5, 0x14)
    return _line(bytes([IN]) + (field | crc << 11).to_bytes(2, "little"))


def ack() -> list[str]:
    """Valid ACK handshake."""
    return _line(bytes([ACK]))


def selftest() -> None:
    """Check hand-derived waveforms and literal CRC bytes, never a computed CRC."""
    head = "KJKJKJKK KKJKJKKK "  # SYNC, DATA0
    cases = [
        (ack(), "KJKJKJKK JJKJJKKK ZZJ"),
        (token(0, 0), "KJKJKJKK KJKKJJJK JKJKJKJK JKJKKJKJ ZZJ"),
        (wire(b""), head + "JKJKJKJK JKJKJKJK ZZJ"),
        (wire(b"", bad_crc=True), head + "KJKJKJKJ KJKJKJKJ ZZJ"),
        (wire(b"", bad_pid=True), "KJKJKJKK KKJKKJJJ KJKJKJKJ KJKJKJKJ ZZJ"),
        (wire(b"\xfa"), head + "JJKKKKKK JKJKJKKK JKKKKKKK J ZZJ"),
        (wire(b"\xfa", omit_stuff=True), head + "JJKKKKKK JKJKJKKK JKKKKKKK ZZJ"),
        (wire(b"\xff"), head + "KKKKJJJJJ KJKJKJKJ JJJJJJKKK ZZJ"),
        (wire(b"\xff", omit_stuff=True), head + "KKKKKKKK JKJKJKJK KKKKKKJJJ ZZJ"),
        (token(0x15, 0xE), "".join(_line(bytes.fromhex("6915EF")))),
        (token(0x70, 0x4), "".join(_line(bytes.fromhex("697072")))),
    ]
    for data, crc in (("00010203", "EF7A"), ("23456789", "0E1C"),
                      ("8006000100004000", "DD94"), ("313233343536373839", "C8B4")):
        cases.append((wire(bytes.fromhex(data)),
                      "".join(_line(bytes.fromhex("C3" + data + crc)))))
    for number, (got, want) in enumerate(cases):
        if "".join(got) != want.replace(" ", ""):
            raise AssertionError(f"case {number}: got {''.join(got)}, want {want}")
    try:
        wire(b"", omit_stuff=True)
    except ValueError:
        return
    raise AssertionError("omit_stuff accepted a packet with no stuff bit")


if __name__ == "__main__":
    selftest()
    print("usb low-speed stimulus selftest: ok")
