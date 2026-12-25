"""A partner that reacts to the chip. On one wire with a pull-up it sends a byte, waits for the chip to answer with the byte plus one, and then sends the next.

    python3 chip/examples/partner.py
"""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from arch.lanes import Lanes
from chip.cosim import compare, rename

CHIP = """
next:   wait line 0             ; start bit
        when A                  ; 2 clocks after the edge on the wire
        add A 94                ; so this is the middle of the first of 8 bits
        mov B 8
bit:    samplet line A
        add A 64
        shr S 1                 ; lowest bit first
        branch 0 low
        or S 128
low:    sub B 1
        if B != 0 bit
        add S 1
        and S 255
        or S 256                ; a 1 above the top bit, to see the end
        add A 64                ; half a bit after the stop bit
        drivet line 0 A
        add A 64
send:   if S & 1 one
        drivet line 0 A
        goto then
one:    drivet line Z A
then:   add A 64
        shr S 1
        if S != 1 send
        drivet line Z A @4      ; 4 clocks, so that the chip does not take its own last 0 for a start bit
        goto next
"""


def partner(values):
    """Yields what it does with the wire, 0 or Z, and gets the level of the wire on every clock."""
    for value in values:
        for level in [0] + [value >> i & 1 for i in range(8)] + [1]:
            for _ in range(64):
                seen = yield "Z" if level else "0"
        for _ in range(1000):                   # until the chip begins, but not for ever: a program with a bug may never answer
            if seen == "0":
                break
            seen = yield "Z"
        else:
            raise SystemExit(f"no answer to {value} within 1,000 clocks")
        for _ in range(31):
            seen = yield "Z"
        answer = 0
        for i in range(8):
            for _ in range(64):
                seen = yield "Z"
            answer |= int(seen) << i
        for _ in range(100):
            yield "Z"
        print(f"sent {value}, got {answer}")
        assert answer == value + 1 & 255


def main():
    chip = Lanes(("line",), most=4, together=True)
    chip.load([CHIP])
    other = partner([65, 0, 255, 170])
    ours, theirs, levels = "Z", next(other), []
    while True:
        level = "0" if "0" in (ours, theirs) else "1"
        levels.append([int(level)] + [1] * 6)   # the chip has seven pins, and we use the first
        chip.drive({"line": level})
        ours = chip.step(1)["line"]             # what the chip does on the next clock
        try:
            theirs = other.send(level)
        except StopIteration:
            break
    compare(rename([CHIP], ("line",)), levels)
    print(f"the Verilog does the same on all {len(levels):,} clocks")


if __name__ == "__main__":
    main()
