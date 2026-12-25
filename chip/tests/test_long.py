"""A chip runs for hours, and every other test ends within a few thousand clocks. Here three groups with seven lanes run for several turns of the 16-bit clock. Whatever they compute builds on
all that came before, so one lost count, edge, stored word or clock shows on every clock after it.

    python3 chip/tests/test_long.py 3000000     more clocks than the 150,000 in `make check`"""

import random
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from chip.cosim import DRAIN, PINS, build, compare

# lane 0 makes pulses at exact distances, each counted from the last one. Lane 1 sums up when p1 changed. Lane 2 sums up the memory and changes a word of it. Lane 3 reports
FOUR = """
        if B == 1 edges
        if B == 2 sums
        if B == 3 tells
        now A
beat:   add A 3001
        drivet p0 1 A
        add A 7
        drivet p0 0 A
        goto beat
edges:  sample p1
        change p1
        when A
        add S A
        put S 1
        goto edges
sums:   mov B 0
word:   ld A B 0
        add S A
        add B 1
        if B < 200 word
        and A 127
        st S A 0
        put S 2
        goto sums
tells:  get A 1
        get B 2
        host mask A B
        sleep 4000
        goto tells
"""
# lane 0 waits for p3 with a time limit and counts both ends. Lane 1 sends a byte and its own start and stop bit, again and again
TWO = """
        if B == 1 sends
limit:  now A
        add A 900
        waitt p3 1 A missed
        when A
        add S A
        post A 3
        wait p3 0
        goto limit
missed: add S 1
        post S 4
        goto limit
sends:  drive p2 0 @28
        load8 10110010
        loop 1 8
        shift p2 @28
        drive p2 1 @28
        add A 1
        if A & 15 sends
        host byte A
        goto sends
"""
ONE = """
        set B 1
top:    loop 4 255
        add A B
        xor S A
        shl B 1
        add B 1
        call mix 10101010
        edge A p5
        add S A
        put S 5
        get A 3
        xor S A
        if S & 7 top
        host mask S B
        goto top
mix:    xor S 1234
        get A 6
        add S A
        ret 0
"""


def run(clocks, seed=50):
    rng = random.Random(seed)
    level, pads, left = [1] * 7, [], [1] * 7
    for _ in range(clocks):
        for i in range(7):
            left[i] -= 1
            if not left[i]:
                level[i] ^= 1
                left[i] = rng.choice((1, 2, 5, 60, 700, 1500))
        pads.append(tuple(level))
    exe = build(3, 4, flags=(f"-Pbench.ROOM={clocks + DRAIN}",))
    return compare([(FOUR, 4, {a: rng.randrange(65536) for a in range(200)}), (TWO, 2), (ONE, 1)], pads, rng=rng, exe=exe, room=True)


class Long(unittest.TestCase):
    def test_several_turns_of_the_clock(self):
        m = run(150000)
        self.assertFalse(m.faults)
        self.assertFalse(any(c.late for c in m.contexts), "every pulse was made in time")
        self.assertGreater(len(m.records), 40)
        self.assertEqual({c.group for c in m.contexts for r in m.records[-20:] if m.contexts[r[1]] is c}, {0, 1, 2}, "every group is still at work at the end")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        n = int(sys.argv.pop())
        print(f"{n:,} clocks, {n / 65536:.0f} turns of the clock: model and Verilog agree on every one. {len(run(n).records)} records")
    else:
        unittest.main()
