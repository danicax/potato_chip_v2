"""Dedicated single-protocol firmware images for the unchanged V2 G3.

SPI6 assumes a synchronous peer with an exact three-clock select lead,
three clocks per half bit and no pauses. The two groups have distinct
jobs in one protocol. A separate image handles asynchronous REQ/ACK.
"""
from argparse import ArgumentParser
from pathlib import Path

from chip import cosim
from v2.builder import legacy

ACK = """listen: wait p1 1
    drive p3 0
    wait p1 0
    drive p3 Z
    goto listen"""

# The wait matches the first sample. Shift in the next three on consecutive
# clocks, then test the entire window before changing the open-drain pin.
FILTERED_ACK = """listen: wait p1 1
    in p1
    in p1
    in p1
    and S 7
    if S != 7 listen
    drive p3 0
held: wait p1 0
    in p1
    in p1
    in p1
    and S 7
    if S != 0 held
    drive p3 Z
    goto listen"""

RELEASE = """listen: wait p2 0
    wait p2 1
    drive p3 Z
    goto listen"""


def spi6(mode, xor=0xa5):
    if type(mode) is not int or mode not in range(4) or type(xor) is not int or not 0 <= xor <= 255:
        raise ValueError("invalid SPI mode or XOR byte")
    polarity, phase = divmod(mode, 2)
    # Clock A follows the leading edge. An absent leading level at its
    # deadline exits the unrolled byte immediately on an aborted frame.
    edge = f"waitt p1 {1-polarity} A recover"
    code = ["listen: wait p2 0", "when A", "add A 3"]
    for i in range(7):
        code += [edge, "add A 6", "in p0", f"sleep {2 if i == 6 else 3}"]
    for bit in range(7, -1, -1):
        # The first decision precedes the final input. Its MSB is
        # already present in S[6]. All later decisions use the full S.
        mask = 1 << min(bit, 6)
        code.append(f"bit{bit}: if S & {mask} one{bit}")
        for value in (0, 1):
            out = value ^ ((xor >> bit) & 1)
            code.append((f"one{bit}: " if value else "") + edge)
            sample = "in p0" if bit == 7 else "sleep 1"
            launch = f"drive p3 {out}"
            code += (["add A 6", sample, launch] if phase else [launch, sample, "add A 6"])
            code += [f"goto bit{bit-1}" if bit else "goto recover"]
    code += ["recover: wait p2 1", "goto listen"]
    return "\n".join(code)


def spi_image(mode, *, period=6, select_lead=3, pause=0, xor=0xa5):
    if any(type(v) is not int for v in (period, select_lead, pause)) or (period, select_lead, pause) != (6, 3, 0):
        raise ValueError("the SPI6 schedule requires six clocks per bit, three clocks of lead and no pause")
    return legacy(cosim.PINS, [RELEASE, spi6(mode, xor)])


def ack_image(filtered=False):
    if type(filtered) is not bool:
        raise ValueError("filtered must be boolean")
    return legacy(cosim.PINS, [FILTERED_ACK if filtered else ACK])


def write_images(dest):
    dest.mkdir(parents=True, exist_ok=True)
    for i in range(4):
        stem = dest / f"spi6-mode{i}"
        stem.with_suffix(".bin").write_bytes(spi_image(i))
        stem.with_suffix(".asm").write_text(spi6(i)+"\n")
    (dest/"release.asm").write_text(RELEASE+"\n")
    for name, filtered in (("ack", False), ("ack-filtered", True)):
        (dest/f"{name}.bin").write_bytes(ack_image(filtered))
        (dest/f"{name}.asm").write_text((FILTERED_ACK if filtered else ACK)+"\n")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    write_images(parser.parse_args().dest)
