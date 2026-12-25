"""The bring-up programs give their known answers on the Verilog, through a slow host, with nothing connected to the pins."""

from functools import lru_cache
import itertools
import random
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from chip import bringup, host
from chip.asm import OPS, image
from chip.tests.test_cosim import random_program
from chip.tests.test_wild import MEMORY, PERIOD, TOOLS, Bench, Wild


@lru_cache(None)
def steps(count=24):
    return bringup.steps(count=count)


def visit(b, steps):
    """One visit of a slow host that runs these steps one after the other without a reset in between, as chip/board.py does. Returns what it must be shown:
    [(name of the step, value, which bits count)], one for each byte that it asks for. This host cannot wait for an answer. In a conversation it asks for
    room before each word, speaks at a pace that leaves room, and the answers are compared afterwards."""
    want = []
    for s in steps:
        b.talk(bringup.talk(s), 5 * PERIOD)
        if "say" in s:
            b.now += s["first"] * PERIOD
            for to_group, number, word in s["say"]:
                if to_group:
                    b.ask(1, 5 * PERIOD, host.STATUS + number)
                    want.append((s["name"], 2, 2))
                b.talk(host.slow(host.send(number, word) if to_group else host.share(number, word)), 5 * PERIOD)
        b.now += s["wait"] * PERIOD
        b.ask(len(s["answer"]), 5 * PERIOD)
        for g in range(3):
            b.ask(1, 5 * PERIOD, host.STATUS + g)
        want += [(s["name"], value, mask) for value, mask in zip(s["answer"] + s["status"], s.get("mask", [255] * len(s["answer"])) + [255] * 3)]
    return want


class BringUp(Wild):
    """Uses the bench of the tests for an untidy world, not its tests."""

    def test_two_words_that_trade_places_change_the_answer(self):
        """bringup.told says so for the words of the file's seed, 11, and for no others (I-171, found by Astra: with seed 767 two words of
        group 1 give the same sum). In the model, on a chip with nothing left over: every two words of one group swapped, in both conversations
        that send words to every group"""
        swaps = 0
        for s in bringup.talks()[::2]:
            say = [tuple(x) for x in s["say"]]
            plain = bringup.masked(bringup.converse(s["program"], say, 3, None))
            for g in range(3):
                where = [i for i, (to_group, number, _) in enumerate(say) if to_group and number == g]
                for i, j in itertools.combinations(where, 2):
                    other = list(say)
                    other[i], other[j] = (1, g, say[j][2]), (1, g, say[i][2])
                    if say[i][2] != say[j][2]:
                        swaps += 1
                        self.assertNotEqual(bringup.masked(bringup.converse(s["program"], other, 3, None)), plain, (s["name"], g, i, j))
        self.assertEqual(swaps, 153)                                        # 6 words for each group in the one, 9 in the other

    def test_every_conversation(self):
        """The last steps: the host writes the shared registers and sends words after the start, and the lanes tell what arrived. In one visit and in the order
        of the file, since the third looks for what the second left behind: a word that nobody took, a lane that still waits, a value in shared register 5, 6 or 7.
        A value left in registers 0 to 4 is not seen, since the host writes them before any lane reads them (I-162, found by Astra).
        The clocks in the records depend on the host and do not count. Everything else must be what the model wrote down."""
        talks = bringup.talks()
        self.assertEqual([(s["name"], s["status"]) for s in talks], [("words 0", [2, 2, 2]), ("left over", [0, 3, 2]), ("words 1", [2, 2, 2])])
        for s in talks:
            records = host.records(s["answer"])
            self.assertEqual(sum(s["mask"]), 255 * (len(s["answer"]) - 2 * len(records)), "only the two bytes of each clock are left out")
        self.assertEqual({w for s in talks[::2] for g, n, w in s["say"] if not g and w == 0}, set(), "a shared register that is written 0 would look like one that was never written")
        b = Bench(random.Random(7))
        b.wake()
        want = visit(b, talks)
        got, _, _ = self.play(b, back=1)
        self.assertEqual(len(got), len(want))
        self.assertEqual([(name, byte & mask) for byte, (name, _, mask) in zip(got, want)], [(name, value & mask) for name, value, mask in want])
        for s in talks[::2]:                # each lane's first record is a shared register as it found it, before the host wrote any: 0, also after the step that filled all eight
            self.assertEqual([r[4] for r in host.records(s["answer"])][:3], [(0,)] * 3)

    def test_every_step(self):
        every = steps()
        for s in every:
            with self.subTest(s["name"]):
                b = Bench(random.Random(5))
                b.wake()
                b.talk(bringup.talk(s), 5 * PERIOD)
                b.now += s["wait"] * PERIOD
                b.ask(len(s["answer"]), 5 * PERIOD)
                for g in range(3):
                    b.ask(1, 5 * PERIOD, host.STATUS + g)
                got, _, _ = self.play(b, back=1)
                self.assertEqual(got, s["answer"] + s["status"])

    def test_floating_pins_do_not_matter(self):
        """Nothing drives the pins before the start, so they may show anything then. A healthy chip must pass all the same (I-055)."""
        every = steps()
        for levels in (0, 0b0101101):
            for s in every:
                with self.subTest(s["name"], levels=levels):
                    b = Bench(random.Random(6))
                    b.events += [(0, 8 + i, levels >> i & 1) for i in range(7)]
                    b.wake()
                    b.talk(bringup.talk(s), 5 * PERIOD)
                    b.now += s["wait"] * PERIOD
                    b.ask(len(s["answer"]), 5 * PERIOD)
                    self.assertEqual(self.play(b, back=1)[0], s["answer"])
        depends = [("edge A p0\nhost byte A", 1, {}), ("", 1, {}), ("", 1, {})]
        self.assertIsNone(bringup.expect(depends), "a program like this may not become a bring-up program")

    def after_another(self, exe=None):
        """Steps that give another answer when a random program, stopped at a random moment, ran before them. Some registers keep what it left there, behind flags that a stop clears."""
        healthy, self.exe, rng, wrong, stopped = self.exe, exe or self.exe, random.Random(31), [], 0
        try:
            for n, s in enumerate(steps()):
                before = [(random_program(rng, 70), rng.choice((1, 2, 4)), {a: rng.randrange(65536) for a in range(0, 256, 5)}) for _ in range(3)]
                before[n % 3] = ("loop 3 256\nadd A 1 @9\nadd B 1 @9\nadd S 1 @9", rng.choice((1, 2, 4)), {})        # one group is always stopped inside a loop
                b = Bench(random.Random(7))
                b.wake()
                b.talk(host.slow(host.load(image(bringup.PINS, before))), 5 * PERIOD)
                b.now += rng.randrange(20, 900) * PERIOD + rng.randrange(PERIOD)
                if rng.random() < 0.5:                      # a word that nobody has taken yet
                    b.talk(host.slow(host.send(rng.randrange(3), 0xBEEF)), 5 * PERIOD)
                b.ask(1, 5 * PERIOD, host.STATUS)
                b.ask(rng.randrange(9), 5 * PERIOD)         # and perhaps a record that is half read
                b.talk(bringup.talk(s), 5 * PERIOD)
                b.now += s["wait"] * PERIOD
                size = b.asked
                b.ask(len(s["answer"]), 5 * PERIOD)
                for g in range(3):
                    b.ask(1, 5 * PERIOD, host.STATUS + g)
                got = self.play(b, back=1)[0]
                stopped += bool(got[0] is not None and got[0] & 1)
                if got[size:] != s["answer"] + s["status"]:
                    wrong.append(s["name"])
        finally:
            self.exe = healthy
        self.assertGreater(stopped, 8, "the first program should often still run when it is stopped")
        return wrong

    def test_nothing_is_left_of_a_program_that_was_stopped(self):
        self.assertEqual(self.after_another(), [])

    def test_something_left_would_be_noticed(self):
        lane = (ROOT / "chip/rtl/lane_group.sv").read_text()
        start = lane.index("if (!run) begin")
        # of a loop's two counters either one is enough: it goes round only while both are not 0
        for flags in (("linked[i] <= 0;",), ("loop_left[i] <= 0;", "loop_more[i] <= 0;"), ("last[i] <= 0;",), ("wait_time[i] <= 0;",)):
            with self.subTest(flags), tempfile.TemporaryDirectory() as d:
                left = lane[start:]
                for flag in flags:
                    self.assertIn(flag, left[:left.index("end else begin")])
                    left = left.replace(flag, "", 1)
                Path(d, "lane.sv").write_text(lane[:start] + left)
                self.assertNotEqual(self.after_another(self.around(Path(d, "left.vvp"), [ROOT / "chip/rtl/tt_lanes.sv", Path(d, "lane.sv")])), [])

    def test_a_store_that_reaches_the_other_half_of_a_word_is_noticed(self):
        """One of the memory's 32 write-mask bits is stuck, in each of its four bytes in turn. The first memory program must send something else than it should."""
        top = (ROOT / "chip/rtl/tt_lanes.sv").read_text()
        self.assertEqual(top.count(".A_BM(mask)"), 1)
        step, healthy = steps(0)[0], self.exe
        try:
            for bit in (None, 0, 13, 17, 24):
                with tempfile.TemporaryDirectory() as d, self.subTest(bit):
                    Path(d, "top.sv").write_text(top if bit is None else top.replace(".A_BM(mask)", f".A_BM(mask | 32'd{1 << bit})"))
                    # the copy without a stuck bit is the chip's own Verilog, and is watched like it (I-122, found by Astra: it was not)
                    self.exe = self.around(Path(d, "stuck.vvp"), [Path(d, "top.sv"), ROOT / "chip/rtl/lane_group.sv"])
                    b = Bench(random.Random(5))
                    b.wake()
                    b.talk(bringup.talk(step), 5 * PERIOD)
                    b.now += step["wait"] * PERIOD
                    b.ask(len(step["answer"]), 5 * PERIOD)
                    self.assertEqual(self.play(b, back=1)[0] == step["answer"], bit is None)
        finally:
            self.exe = healthy

    def test_they_use_everything(self):
        every = steps()
        text = "\n".join(t if isinstance(t, str) else t[0] for s in every for t in s["program"])
        used = {w for line in text.split("\n") for w in line.split(":")[-1].split()[:1]}
        everything = {op.rstrip("_") for op in OPS if op not in ("take", "halt") and op[0].isalpha()} | {"if"}
        self.assertEqual(everything - used, set(), "`take` has its own tests, because its clock depends on the host")
        self.assertEqual({k if isinstance(t, tuple) else 1 for s in every for t in s["program"] for k in ([t[1]] if isinstance(t, tuple) else [1])}, {1, 2, 4})
        for pin in bringup.PINS:
            for op in ("drive", "shift", "sample", "in", "edge", "wait", "change"):
                self.assertRegex(text, rf"\b{op} ([ABS] )?{pin}\b")
        for s in every[:3]:
            self.assertEqual({r[0] for r in host.records(s["answer"])}, {7}, "a memory test that finds an error sends another kind of record")


for name in [n for n in dir(Wild) if n.startswith("test_")]:
    setattr(BringUp, name, None)                # they run in their own module


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(map(BringUp, [name for name, test in vars(BringUp).items() if name.startswith("test_") and test]))      # not those of Wild, which run by themselves


if __name__ == "__main__":
    unittest.main()
