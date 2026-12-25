"""Every example of the manual does what it says, on the model and on the Verilog, and the runner notices when one does not."""

import contextlib
import io
from pathlib import Path
import re
import runpy
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from arch.lanes import Lanes
from arch.machine import Fault
from chip.cosim import compare, rename
from chip.run import parse, play, problems, rename_idle

FILES = sorted((ROOT / "chip/examples").glob("*.txt"))
MANUAL = (ROOT / "chip/MANUAL.md").read_text()


class Examples(unittest.TestCase):
    def test_all_on_model_and_chip(self):
        self.assertGreaterEqual(len(FILES), 8)
        for file in FILES:
            with self.subTest(file.name):
                job = parse(file.read_text())
                m, pads, did = play(job)
                self.assertEqual(problems(job, m, did), [])
                self.assertTrue(job["want"] or job["want_pins"], "an example must say what it expects")
                compare(rename(job["program"], job["pins"]), pads, idle=rename_idle(job), says=job["says"])

    def test_a_wrong_expectation_is_noticed(self):
        for file in FILES:
            with self.subTest(file.name):
                job = parse(file.read_text())
                job["want"] = [(k, v ^ 1) for k, v in job["want"]]
                job["want_pins"] = {p: w[:-1] + [(w[-1][0] + 1, w[-1][1])] for p, w in job["want_pins"].items()}
                self.assertTrue(problems(job, *play(job)[::2]))

    def test_what_the_chip_cannot_load_is_refused(self):
        add = "add A 1\n"
        for text in ("a: goto a @3", "a: if A == 0 a @3", "ret 0 @2", "sleep 3 @9", "sleep 4097", "drive q 1 @65", "host byte 256", "host byte A 5", "mov A 4096", "set A 65536",
                     "put A 8", "loop 16 2\n" + add * 16, "loop 1 257\n" + add, "loop 2 2\nloop 1 2\n" + add * 2, "loop 1 2\na: goto a", add * 256, "data 110 1\n" + add * 200):
            with self.subTest(text[:30]), self.assertRaises(Fault):
                play(parse("pins q\nrun 20\ngroup\n" + text))
        for text in ("sleep 4096", "drive q 1 @64", "host byte 255", "mov A 4095", "set A 65535", "put A 7", "loop 15 256\n" + add * 15, add * 255, "data 0 1\n" + add * 127):
            with self.subTest(text[:30]):
                play(parse("pins q\nrun 20\ngroup\n" + text))

    def test_the_manual_names_every_instruction_and_example(self):
        for name in {*Lanes.shape} - {"if"}:
            self.assertIn(f"`{name}", MANUAL)
        for file in FILES:
            self.assertIn(file.name, MANUAL)


class Recipes(unittest.TestCase):
    """What the manual tells a newcomer to write, word for word where it can be."""

    def play(self, text, clocks, level=lambda t: 1):
        pads = [[level(t)] + [1] * 6 for t in range(clocks)]
        m, outs = Lanes(("P",), most=4, together=True), []
        m.load([text])
        for row in pads:
            m.drive({"P": str(row[0])})
            outs.append(m.step(1)["P"])
        compare(rename([text], ("P",)), pads)
        return m, outs

    def recipe(self, title):
        block = MANUAL.split(f"**{title}")[1].split("\n- **")[0].split("\n\n")[0]
        return re.findall(r"`([^`]+)`", block)

    def test_a_partner_that_reacts(self):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            runpy.run_path(str(ROOT / "chip/examples/partner.py"), run_name="__main__")
        self.assertIn("sent 255, got 0", said.getvalue())
        self.assertIn("the Verilog does the same", said.getvalue())
        self.assertIn("chip/examples/partner.py", MANUAL)

    def test_the_python_in_the_manual(self):
        code = MANUAL.split("```python\n")[1].split("```")[0]
        with contextlib.redirect_stdout(io.StringIO()) as said:
            exec(code, {})
        self.assertEqual(said.getvalue().splitlines(), ["[(44, 'byte', 42)]", "[] None [False]"])
        self.assertIn("# [(44, 'byte', 42)]", code)

    def test_small_print(self):
        """What newcomers had to look up in the model (evals/rehearsals)."""
        falls = lambda t: int(t < 30)
        values = lambda text, level=lambda t: 1: [r[2] for r in self.play(text, 160, level)[0].host]
        self.assertEqual(values("sleep 60\nwait P 0\nwhen A\nhost byte A\nedge A P\nhost byte A", falls), [64, 32])
        self.assertEqual(values("host byte 1\ngoto end\nhost byte 2\nend:"), [1])
        m, _ = self.play("set A 10\nsleep 40\nuntil A\nhost byte 1\nwaitt P 0 A gone\nhost byte 2\ngone: host byte 3", 160)
        self.assertEqual(([r[2] for r in m.host], m.contexts[0].late), ([1, 3], False))
        for a, sees in ((31, 1), (32, 0)):                       # `samplet P A` sees the wire of clock A - 2
            self.assertEqual(values(f"set A {a}\nsamplet P A\nbranch 0 low\nhost byte 1\ngoto end\nlow: host byte 0\nend:", falls), [sees])
        frame = "wait P 0\nset A 60\nmore: waitt P 1 A bit\ngoto end\nbit: in P\nadd A 20\ngoto more\nend: host byte S A"
        self.assertEqual([r[1:] for r in self.play(frame, 260, lambda t: int(t < 30 or t >= 130))[0].host], [("byte", 140 << 16)])      # four bits, at 60 to 120, then the end

    def test_a_partner_that_gets_no_answer_gives_up(self):
        space = runpy.run_path(str(ROOT / "chip/examples/partner.py"))
        mute = space["CHIP"].replace("drivet line 0 A", "drivet line Z A")
        self.assertNotEqual(mute, space["CHIP"])
        space["main"].__globals__["CHIP"] = mute
        with self.assertRaisesRegex(SystemExit, "no answer to 65"):
            space["main"]()

    def test_turn_a_byte_round(self):
        steps = [s for s in self.recipe("Turn a byte round") if " " in s]
        self.assertEqual(steps[:2], ["set B 0", "loop 5 8"])
        for value in (0, 1, 0x80, 0xA7, 255):
            m, _ = self.play("\n".join([f"set A {value}", *steps, "host byte B"]), 70)
            self.assertEqual(m.host[0][2], int(f"{value:08b}"[::-1], 2))

    def test_send_a_word_at_exact_clocks(self):
        steps = [s for s in self.recipe("Send a word at exact clocks.") if " " in s]
        self.assertEqual(len(steps), 7)
        for value in (0, 1, 0x155, 1023):
            _, outs = self.play("\n".join([f"set S {value | 1024}", "set A 40", *steps, "drivet P Z A"]), 740)
            self.assertEqual("".join(outs[40:40 + 640]), "".join(str(value >> i & 1) * 64 for i in range(10)))
            self.assertEqual((outs[39], outs[680]), ("Z", "Z"))

    def test_when_the_chip_sees_its_own_pin(self):
        """`drivet P 0 A` is on the wire from A + 1, and a `sample` on A + 3 is the first to see it."""
        for later, sees in ((1, 1), (2, 1), (3, 0)):
            text = f"set A 40\nset B {40 + later}\ndrivet P 0 A\nsamplet P B\nbranch 0 low\nhost byte 1\ngoto end\nlow: host byte 0\nend: sleep 1"
            m, outs = self.play(text, 80, lambda t: int(t < 41))
            self.assertEqual((m.host[0][2], outs.index("0")), (sees, 40))     # outs[40] is what the chip drives after clock 40: on the wire at clock 41

    def test_the_fastest_exact_answer(self):
        """`when A`, `add A N`, `drivet`: exact from N = 3, 6 and 12 on with 1, 2 and 4 lanes, for every lane and phase, and one less is too little."""
        for lanes, least in ((1, 3), (2, 6), (4, 12)):
            self.assertIn(f"{least} with {lanes} lane", MANUAL)
            for n in (least - 1, least, least + 1):
                exact = True
                for at in range(40, 44):
                    for lane in range(lanes):
                        m = Lanes(("P", "Q"), most=4, together=True)
                        m.load([(f"if B != {lane} end\nwait P 0\nwhen A\nadd A {n}\ndrivet Q 0 A\nend: sleep 1", lanes)])
                        clock = 0
                        while True:
                            m.drive({"P": str(int(clock < at)), "Q": "1"})
                            if m.step(1)["Q"] == "0":
                                break
                            clock += 1
                        self.assertEqual(clock == at + n + 2, not any(c.late for c in m.contexts))
                        exact &= clock == at + n + 2
                self.assertEqual(exact, n >= least, (lanes, n))

    def test_a_sample_counts_from_the_edge_on_the_wire(self):
        """`when A`, `add A N`, `samplet Q A` reads what Q had N clocks after P changed, for every lane count."""
        for lanes, least in ((1, 3), (2, 6), (4, 12)):
            for n in (least, 30):
                for shift, sees in ((0, 0), (1, 1)):           # Q falls on clock 50 + n, or one clock later
                    m = Lanes(("P", "Q"), most=4, together=True)
                    text = f"if B != 0 end\nwait P 0\nwhen A\nadd A {n}\nsamplet Q A\nbranch 0 low\nhost byte 1\ngoto end\nlow: host byte 0\nend: sleep 1"
                    m.load([(text, lanes)])
                    pads = [[int(t < 50), int(t < 50 + n + shift)] + [1] * 5 for t in range(130)]
                    for row in pads:
                        m.drive({"P": str(row[0]), "Q": str(row[1])})
                        m.step(1)
                    self.assertEqual([r[2] for r in m.host], [sees], (lanes, n, shift))
                    compare(rename([(text, lanes)], ("P", "Q")), pads)

    def test_two_wires_on_the_same_clocks(self):
        steps = [s for s in self.recipe("Two wires on the same clocks") if " " in s]
        self.assertEqual(len(steps), 8)
        m, outs = Lanes(("P", "Q", "R"), most=4, together=True), []
        m.load([("\n".join(steps), 2)])
        for t in range(120):
            m.drive({"P": str(int(t < 50)), "Q": "1", "R": "1"})
            outs.append(m.step(1))
        self.assertEqual([next(t for t, o in enumerate(outs) if o[p] == "0") for p in "QR"], [92, 92])
        self.assertFalse(any(c.late for c in m.contexts))

    def test_until_and_in(self):
        for a, sees in ((50, 1), (51, 0)):      # the wire falls at clock 50, so the chip sees it from clock 52
            m, _ = self.play(f"set A {a}\nuntil A\nin P\nhost byte S", 90, lambda t: int(t < 50))
            self.assertEqual(m.host[0][2], sees)


if __name__ == "__main__":
    unittest.main()
