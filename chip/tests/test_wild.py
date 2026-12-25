"""The world outside does not keep to the chip's clock. Hosts of any speed, reset at any moment, programs of random words, clocks that wrap round, and pins that are let go."""

import os
from pathlib import Path
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from arch.machine import KINDS
from chip import host
from chip.asm import image
from chip import cosim
from chip.cosim import MEMORY, PINS, RTL, TOOLS, compare
from chip.tests.test_cosim import random_program as program

PERIOD = 16666                                  # ps, 60 MHz
KIND = {i + 1: k for i, k in enumerate(KINDS)}


class Bench:
    """Events at any time, in ps. Wires that should change together are spread over `skew`."""

    def __init__(self, rng, skew=0, strobe=0):
        self.rng, self.skew, self.events, self.now, self.ui, self.strobe, self.asked = rng, skew, [(0, 16, 0), (0, 17, 1), (0, 15, strobe)] + [(0, 8 + i, 1) for i in range(7)], 0, 0, strobe, 0

    def lines(self, value, earliest=0):
        """New levels on ui. Each wire changes at its own moment within the skew."""
        for i in range(8):
            if (value ^ self.ui) >> i & 1:
                self.events.append((self.now + earliest + self.rng.randrange(self.skew + 1), i, value >> i & 1))
        self.ui = value

    def wake(self, reset=100000, late=None):
        """The way in for a slow host that the top of tt_lanes.sv describes. With `late` the strobe stays as it is until that long after the end of reset."""
        self.lines(host.SLOW)
        begin = self.now
        # 03 has to be on all of ui two clocks before reset ends. With wires that are spread over more than the reset, it was not, and the
        # chip went slow some clocks late or not by the manual: found by chip/tests/rules.sv in 4 of the 39 visits of the first test below.
        self.now += max(reset, self.skew + 2 * PERIOD) + self.rng.randrange(PERIOD)
        self.events.append((self.now, 16, 1))
        self.events.append((begin + self.skew if late is None else self.now + late, 15, 0))
        self.strobe = 0
        self.now += max(late or 0, 0) + 4 * PERIOD

    def byte(self, value, gap, answer=False, hold=4 * PERIOD):
        """One byte of a slow host: the old one has been held long enough, the new one is there before the strobe changes, and the answer is taken just before the next change."""
        self.lines(value)
        self.now += max(self.skew + 1, gap - hold)      # the last wire of the byte can come `skew` after the first, and the change one ps after that (I-129, found by Astra)
        self.strobe ^= 1
        self.events.append((self.now, 15, self.strobe))
        self.now += hold
        if answer:
            self.events.append((self.now, 20, self.asked))
            self.asked += 1

    def talk(self, bytes_, gap):
        for b in bytes_:
            self.byte(b, gap() if callable(gap) else gap)

    def ask(self, count, gap, what=host.READ):
        for _ in range(count):
            self.byte(0x80 | what, gap() if callable(gap) else gap, answer=True)


class Wild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.exe = Path(cls.folder.name, "wild.vvp")
        cls.around(cls.exe, os.environ.get("CHIP_RTL", "").split() or RTL)

    @staticmethod
    def around(exe, rtl):
        """This bench around the chip's Verilog, or around a chip that a test has changed"""
        return cosim.bench(exe, "wild_tb", ROOT / "chip/tests/wild_tb.sv", rtl)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def play(self, b, taps=0, back=0):
        """Bytes that the host saw, pin changes (clock, enables, levels), other lines."""
        file = Path(self.folder.name, "events.txt")
        events = sorted([*b.events, (b.now + 20 * PERIOD, 30, 0)], key=lambda e: e[0])
        file.write_text("\n".join(f"{t} {w} {v}" for t, w, v in events))
        option, report = cosim.note(self.exe)
        out = subprocess.run([TOOLS / "vvp", "-n", self.exe, f"+file={file}", f"+period={PERIOD}", f"+taps={taps}", f"+back={back}", *option], check=True, capture_output=True, text=True).stdout.splitlines()
        cosim.whole(report)
        lines = [line.split() for line in out if line]
        self.assertFalse([w for w in lines if w[0] == "X"], "a pin is undefined")
        return ([int(w[2], 16) if "x" not in w[2].lower() else None for w in lines if w[0] == "U"], [(int(w[1]), w[2], w[3]) for w in lines if w[0] == "P"],
                [w for w in lines if w[0] not in "UP"])

    def test_every_wire_of_a_byte_is_there_before_the_strobe(self):
        """I-129, found by Astra: with the wires spread over as much time as the host leaves before the strobe, the last wire could change
        at the very instant of the strobe, and the manual wants the byte there before it. With seed 6896 it did."""
        for seed in [6896, *range(300)]:
            for skew in (PERIOD, 3 * PERIOD):
                b = Bench(random.Random(seed), skew)
                b.wake()
                first = len(b.events)
                b.byte(0x81, 5 * PERIOD)
                wires, strobe = [t for t, pin, _ in b.events[first:] if pin < 8], [t for t, pin, _ in b.events[first:] if pin == 15]
                self.assertLess(max(wires), strobe[0], (seed, skew))

    # no group sends more than the four records that can wait for a host, however slow it is
    TALKER = [("set A 4660\nadd A B\nhost mask A B", 4), "drive p1 1 @9\ndrive p1 0\nhost byte 9",
              "take A\nadd A 1\nhost byte A\nget B 5\nhost mask B A"]

    def expected(self, sent=(), shared=()):
        """Records of TALKER in any order, without the clocks, because some depend on when the host spoke."""
        return sorted([(7, 0, j, (4660 + j, j)) for j in range(4)] + [(1, 1, 0, (9,)), (1, 2, 0, (sent + 1,)), (7, 2, 0, (shared, sent + 1))])

    def visit(self, rng, gap, skew, strobe=0, late=None):
        """A whole session: load, start, talk to the running chip, read everything."""
        b = Bench(rng, skew, strobe)
        b.wake(late=late)
        word, value = rng.randrange(65535), rng.randrange(65536)
        b.talk(host.slow([*host.load(image(PINS, self.TALKER))]), gap)
        b.ask(50, gap)
        b.talk(host.slow([*host.share(5, value), *host.send(2, word)]), gap)
        b.ask(30, gap)
        b.ask(1, gap, host.STATUS + 2)
        got, pins, rest = self.play(b)
        stream = []
        for byte in got[:-1]:                   # zeros between records mean that none was waiting
            stream.append(byte)
        found, i = [], 0
        while i < len(stream):
            if not stream[i]:
                i += 1
                continue
            r = host.records(stream[i:])
            if not r:
                break
            found.append(r[0])
            i += 7 if stream[i] & 0x80 else 5
        return found, pins, got[-1], word, value

    def check_visit(self, *a, **k):
        found, pins, status, word, value = self.visit(*a, **k)
        self.assertEqual(sorted((*r[:3], r[4]) for r in found), self.expected(word, value))
        self.assertEqual(sorted(r[3] for r in found if r[1] < 2), [12, 13, 14, 14, 15])
        self.assertEqual(pins, [(5, "0000010", "0000010"), (14, "0000010", "0000000")])
        self.assertEqual(status, 0b00010, "all lanes finished, nothing wrong, room for a word")

    def test_a_slow_host_at_any_speed_and_phase(self):
        rng = random.Random(21)
        for gap, skew in [(5 * PERIOD, 0)] * 12 + [(5 * PERIOD + 3000, 3000)] * 12 + [(5 * PERIOD + 777, 500), (100000, 10000), (137311, 40000), (250000, 100000), (1000003, 300000)] * 3:
            with self.subTest(gap=gap, skew=skew):
                self.check_visit(rng, max(gap, 4 * PERIOD + skew), skew)

    def test_a_host_that_speeds_up_and_slows_down(self):
        rng = random.Random(22)
        for _ in range(10):
            self.check_visit(rng, lambda: rng.choice((5 * PERIOD, 5 * PERIOD + rng.randrange(PERIOD), rng.randrange(90000, 600000))) + 2000, 2000)

    def test_the_strobe_may_be_high_while_the_chip_wakes_up(self):
        """Found by Codex Desktop: a held strobe must not leave half a message behind. It may fall before reset ends, at that very moment, or later (I-046).
        The fall comes at whole thirds of a clock from 4 clocks before the end of reset to 12 after it, the end of reset itself among them. I-156,
        found by Astra: the steps were a third of a clock rounded down, so the moment of the end of reset was never tried, nearest were 4 ps before it"""
        rng = random.Random(23)
        for late in (None, *(round(k * PERIOD / 3) for k in range(-12, 37)), 100 * PERIOD + 5000):
            with self.subTest(late=late):
                self.check_visit(rng, 6 * PERIOD, 0, strobe=1, late=late)

    def test_a_host_that_lets_go_too_early_is_caught_by_these_tests(self):
        """The control: with the byte held for one clock instead of four, the same visit has to fail."""
        rng, failed = random.Random(24), 0
        for _ in range(6):
            b = Bench(rng)
            b.wake()
            for byte in host.slow(host.load(image(PINS, ["drive p1 1"]))):
                b.byte(byte, 5 * PERIOD, hold=PERIOD)
                b.lines(0x55)                   # the next thing on the wires, much too early
                b.now += 4 * PERIOD
            b.now += 30 * PERIOD
            failed += not self.play(b)[1]
        self.assertGreater(failed, 3)

    def test_reset_at_any_moment(self):
        """Reset or `ena` falls anywhere, also between two clock edges, and afterwards the chip loads and runs as if new."""
        rng = random.Random(25)
        for n in range(40):
            with self.subTest(n=n):
                b = Bench(rng)
                b.wake()
                b.talk(host.slow(host.load(image(PINS, ["set A 9\nx: drive p2 1 @5\ndrive p2 0 @5\npost A 5\nhost byte A\ngoto x", ("y: drive p3 1\nst B B 7\ndrive p3 Z\ngoto y", 4)])))[:rng.choice((20, 400, 2000))], 5 * PERIOD)
                b.now += rng.randrange(40 * PERIOD)
                wire = rng.choice((16, 16, 17))
                b.events.append((b.now, wire, 0))
                b.now += rng.randrange(2 * PERIOD, 9 * PERIOD)
                b.events.append((b.now, 16, 0))
                b.events.append((b.now, 17, 1))
                start = len(b.events)
                b.wake()
                b.talk(host.slow(host.load(image(PINS, ["drive p1 1 @9\ndrive p1 0\nget A 5\nhost byte A"]))), 5 * PERIOD)
                b.now += 30 * PERIOD
                b.ask(6, 5 * PERIOD)
                got, pins, _ = self.play(b)
                self.assertEqual(pins[-2:], [(5, "0000010", "0000010"), (14, "0000010", "0000000")])
                self.assertEqual(got, [0x10, 15, 0, 0, 0, 0], "one record with nothing left over in shared register 5")

    def test_letting_go_does_not_move_the_level(self):
        """I-037. Also when another group drove the pin, when `shift open` lets go, and when the host stops the chip."""
        rng = random.Random(26)
        text = "drive p0 1 @6\ndrive p0 Z @6\ndrive p1 0 @3\ndrive p1 Z @4\nload8 10110111\nloop 1 8\nshift p2 open @3\ndrive p3 1\nsleep 40\ndrive p4 Z\nsleep 2000"
        b = Bench(rng)
        b.wake()
        b.talk(host.slow(host.load(image(PINS, ["sleep 30\ndrive p4 1\nsleep 10\ndrive p4 Z", text, text.replace("p0", "p5").replace("p2", "p6")]))), 5 * PERIOD)
        b.now += 120 * PERIOD
        b.talk([0x81], 5 * PERIOD)
        _, pins, rest = self.play(b)
        self.assertGreater(len(pins), 10)
        self.assertEqual(pins[-1][1], "0000000", "the host stopped the chip while it drove a pin high")
        self.assertIn("1", pins[-2][2])
        self.assertEqual([w for w in rest if w[0] == "DIP"], [])

    ON_PINS = (10, 24, 32, 33, 34, 35, 36, 37, 38, 39)      # edge, waitt, drive, shift, drivet, sample, in, samplet, wait, change

    def test_random_words_as_a_program_disturb_nobody(self):
        """Group 0 runs 256 random words. Groups 1 and 2 do the same on every clock as without it, and afterwards the chip can be loaded again."""
        rng, stopped = random.Random(27), 0
        quiet = lambda text: re.sub(r"\b(get|take) ([ABS]).*", r"add \2 1", text)      # what group 0 may change on purpose is not read
        for n in range(25):
            with self.subTest(n=n):
                others = [(quiet(program(rng, 60)), rng.choice((1, 2, 4)), {}) for _ in range(2)]
                good = image(PINS, [("add A 1\n" * 255, 4), *others])
                words = rng.randbytes(1024)
                if n % 2:                       # only known instructions, so that it lives longer
                    words = b"".join((w & ~(63 << 20) | rng.choice((0, 5, 13, 14, 21, 22, 23, 24, 25, 32, 34, 37, 38, 39, 40, 49, 51, 52, 53, 54, 55)) << 20).to_bytes(4, "little")
                                     for w in (rng.randrange(1 << 32) for _ in range(256)))
                # There is no pin 7 and the assembler cannot name it. In the simulation a lane that waits for it stands still forever, and what comes after it would never be tried. In gates it reads some level (I-049)
                words = b"".join((w ^ (1 << 8 if w >> 20 & 63 in self.ON_PINS and w >> 8 & 7 == 7 else 0)).to_bytes(4, "little") for w in struct.unpack("<256I", words))
                self.assertEqual(good[6:9], bytes([0, 0, 0]))
                seen = []
                for content in (good, good[:9] + words + good[9 + 1024:]):
                    b = Bench(random.Random(1))
                    b.wake()
                    b.talk(host.slow(host.load(content)), 5 * PERIOD)
                    b.now += 700 * PERIOD
                    b.ask(1, 5 * PERIOD, host.STATUS)
                    b.talk(host.slow(host.load(image(PINS, ["drive p1 1 @9\ndrive p1 0\nhost byte 77"]))), 5 * PERIOD)
                    b.now += 30 * PERIOD
                    b.ask(6, 5 * PERIOD)
                    got, pins, rest = self.play(b, taps=1)
                    self.assertEqual(got[1:], [0x10, 14, 0, 77, 0, 0])
                    self.assertEqual([p[1:] for p in pins[-2:]], [("0000010", "0000010"), ("0000010", "0000000")])
                    first = next(i for i, w in enumerate(rest) if int(w[1]) > 600)
                    seen.append([w for w in rest[:first]])
                    stopped += bool(got[0] & 16)
                self.assertGreater(len(seen[0]), 10)
                different = next(((a, b) for a, b in zip(*seen) if a != b), None)       # comparing the lists themselves takes hours when they differ
                self.assertTrue(different is None and len(seen[0]) == len(seen[1]), different)
        self.assertGreater(stopped, 5, "random words should often be illegal, and that should be reported")


class Wrap(unittest.TestCase):
    """The clock has 16 bits. It comes round after 1.1 ms at 60 MHz."""

    def test_random_programs_across_the_wrap(self):
        for seed in range(60):
            rng = random.Random(1000 + seed)
            groups = [(program(rng, 60), rng.choice((1, 2, 4)), {a: rng.randrange(65536) for a in rng.sample(range(256), 12)}) for _ in range(3)]
            level, pads = [1] * 7, []
            for _ in range(900):
                if rng.random() < 0.15:
                    level[rng.randrange(7)] ^= 1
                pads.append(list(level))
            with self.subTest(seed=seed):
                compare(groups, pads, rng=rng, start=65536 - rng.randrange(16, 800) // 4 * 4)

    def test_how_far_ahead_a_clock_can_be(self):
        """Every timed instruction, for clocks just before and after now, and at both ends of what counts as the future. 32,768 ahead is still waited for, 32,769 is the past.
        The manual promises one less."""
        for lanes in (1, 2, 4):
            for start in (0, 65400):
                text = []
                for op in ("until A", "samplet p0 A", "drivet p1 1 A", "waitt p0 0 A out{0}\nout{0}: add S 0", "samplet p0 A 1"):
                    for d in (0, 1, 2, 8, 9, 65535, 65530, 32768 + 40, 49152):
                        text.append(f"now A\nadd A 4000\nsub A 4000\nset S {d}\nadd A S\n{op.format(len(text))}")
                for i in range(0, len(text), 15):
                    compare([("\n".join(text[i:i + 15]) + "\nhost stop", lanes), "", ""], [[1] * 7] * 900, start=start)
                for d, waits in ((32767, True), (32768, False), (32760, True), (32776, False)):
                    for k in range(8):          # the exact boundary needs `now` and the wait on known clocks
                        m = compare([(f"now A\nset S {d + k - 4}\nadd A S\nuntil A\nhost stop", lanes), "", ""], [[1] * 7] * 120, start=start)
                        ahead = d + k - 4 - 3 * lanes           # `until` comes three turns after `now`
                        self.assertEqual(not m.records, 0 < ahead <= 32768, (lanes, d, k))


if __name__ == "__main__":
    unittest.main()
