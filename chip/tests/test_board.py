"""chip/board.py, the program for Tiny Tapeout's demo board, loads and reads the Verilog through an imitation of the board's firmware (fake_board.py).

ALL=yes python3 chip/tests/test_board.py runs all 31 first programs, not three of them."""

import ast
import contextlib
import io
import itertools
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from arch.machine import KINDS
from chip import board, bringup, run
from chip.asm import image
from chip.tests.fake_board import Board
from chip.tests import test_rules as rules


@contextlib.contextmanager
def on(**how):
    """(the imitated board, the chip after `find`)"""
    hz = how.pop("hz", 1_000_000)
    b = Board(**{"pace": 0, **how})
    try:
        with mock.patch.dict(sys.modules, b.modules()), mock.patch.object(time, "sleep_us", lambda us: b.passes(us * 1_000_000), create=True):
            yield b, board.find(hz=hz)
    finally:
        b.close()


def resigned(lines, steps):
    """A file with the right SHA-256 whose first line says that there are this many steps"""
    first, rest = bringup.signed([line.rstrip("\n") for line in lines]).split("\n", 1)
    return json.dumps(dict(json.loads(first), steps=steps)) + "\n" + rest


class OnTheBoard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        every = bringup.steps(count=1 if not os.environ.get("ALL") else 24)
        cls.steps = [s for s in every if s["name"] in ("memory 5aa5", "waits 0", "mixed 0") or os.environ.get("ALL")]
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.file = Path(cls.folder.name) / "checks.jsonl"
        cls.file.write_text(bringup.board(cls.steps))
        cls.one = Path(cls.folder.name) / "one.jsonl"
        cls.one.write_text(bringup.board([s for s in cls.steps if s["name"] == "waits 0"]))

    def check(self, chip):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            return chip.check(self.file), said.getvalue()

    def test_first_programs(self):
        """With a board that needs no time for an access, and whose bits arrive one by one. Uneven and slow clocks let fewer clocks pass for each byte, so they are also quicker to simulate."""
        for how in (dict(hz=4_000_000, skew=100_000), dict(duty=1 / 3), dict(duty=2 / 3, world=0x2D)):
            with self.subTest(**how), on(**how) as (b, chip):
                bad, said = self.check(chip)
                self.assertEqual((bad, said.count("good")), ([], len(self.steps)), said)
                self.assertEqual((b.oe, b.mode, b.enabled), (0x80, 1, True))

    def test_at_48_MHz(self):
        with on(hz=48_000_000, pace=1_500_000) as (_, chip), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(chip.check(self.one), [])

    def test_a_chip_that_is_broken_is_noticed(self):
        for harm in (lambda uo: uo & ~4, lambda uo: uo | 0x20):
            with on(harm=harm) as (_, chip):
                self.assertTrue(self.check(chip)[0])
        wrong = Path(self.folder.name) / "wrong.jsonl"
        text = bringup.board(self.steps[:1]).splitlines()[1]
        at = text.index('"answer": "') + 13
        wrong.write_text(bringup.signed([text[:at] + ("0" if text[at] != "0" else "1") + text[at + 1:]]))
        with on() as (_, chip), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(chip.check(wrong), [self.steps[0]["name"]])

    def test_a_file_that_is_not_complete_is_no_success(self):
        """Codex Desktop's finding I-061"""
        count, a, b, *rest = self.file.read_text().splitlines(keepends=True)
        few = Path(self.folder.name) / "few.jsonl"
        with on() as (_, chip), contextlib.redirect_stdout(io.StringIO()):
            for lines in ([], ["\n"], [count], ['{"steps": 0}\n'], [a, b], [count, b], [count, a, a, *rest], [count, b, a, *rest], [count, a, b, *rest[:-1]], [count, a, b, *rest, a], [count, a.replace('"answer": "', '"answer": "", "was": "')]):
                few.write_text("".join(lines))
                with self.subTest([line[:24] for line in lines]), mock.patch.object(chip, "put") as put, self.assertRaises(ValueError):
                    chip.check(few)
                put.assert_not_called()
            # and what the numbers and the count say when the SHA-256 is right, as in a file that was written wrong
            for lines, says in (([b], "came as number"), ([a, a, *rest], "came as number"), ([b, a, *rest], "came as number"), ([a.replace('"answer": "', '"answer": "", "was": "')], "came as number"),
                                ([a, b, *rest[:-1]], "ends after")):
                few.write_text(resigned(lines, steps=len(rest) + 2))
                with self.subTest([line[:24] for line in lines]), mock.patch.object(chip, "put") as put, self.assertRaisesRegex(ValueError, says):
                    chip.check(few)
                put.assert_not_called()
            few.write_text(resigned([a, b, *rest], steps=len(rest) + 2))
            self.assertEqual(chip.check(few), [])

    def test_a_file_in_which_a_digit_stands_in_place_of_any_byte_is_refused(self):
        """I-172 and I-173, found by Astra: with one digit changed, a message for shared register 8 or an image with a tag that means nothing went to
        the chip, and all 34 steps passed, since the chip looks at fewer bits. Any digit may be the one, so every byte of the file is changed, one
        at a time, and nothing may be sent (I-174: an earlier step was loaded before the wrong one was found)"""
        file = Path(self.folder.name) / "changed.jsonl"
        text = bringup.board(bringup.talks())
        with on() as (_, chip), mock.patch.object(chip, "put") as put:
            for old, new in (("[0, 0, 12202]", "[0, 8, 12202]"), ("[1, 1, 5943]", "[2, 1, 5943]"), ('"image": "20', '"image": "60')):
                self.assertIn(old, text)
                file.write_text(text.replace(old, new, 1))
                with self.subTest(new), self.assertRaisesRegex(ValueError, "SHA-256"):
                    chip.check(file)
            for at, was in enumerate(text):
                file.write_text(text[:at] + ("1" if was != "1" else "2") + text[at + 1:])
                with self.subTest(at=at, was=was), self.assertRaises(ValueError):
                    chip.check(file)
            # a wrong last step in a file with the right SHA-256 is found before the first is sent, too
            *lines, last = text.splitlines()[1:]
            for name in ("answer", "mask"):
                step = json.loads(last)
                step[name] = step[name][:-2]
                file.write_text(bringup.signed([*lines, json.dumps(step)]))
                with self.subTest(name), self.assertRaisesRegex(ValueError, "whole records|the mask of"):
                    chip.check(file)
            put.assert_not_called()
        # I-187, found by Astra: the first line may be written with other spaces. It says the same, and the steps are what they were
        file.write_text(text.replace(": ", ":", 1))
        with on() as (_, chip), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(chip.check(file), [])

    def test_a_file_that_changes_while_the_board_uses_it_gives_no_verdict(self):
        """I-186, found by Astra: the board went through the file, then opened it again to play it and took any end for the end. Cut short after
        the first load, three steps ran and a chip that swaps the bytes of a word passed. The board opens the file four times: for its first
        line, for the SHA-256, for the checks of each step, and to play it. Here the file is another one from the second, the third or the
        fourth time on. (With a file that changes on the disk it is chance how much of the old one Python has read ahead.)"""
        text = bringup.board(self.steps[:2] + bringup.talks())
        first, *rows = text.splitlines(keepends=True)
        digit = rows[2].replace("[0, 0, ", "[0, 8, ", 1)
        self.assertNotEqual(digit, rows[2])
        changed = {"cut short": rows[:3], "one step more": rows + rows[-1:], "two steps in the other order": rows[:3] + rows[:2:-1],
                   "a digit in one step": rows[:2] + [digit] + rows[3:], "no step": [], "another first line and all else the same": None}
        for (name, now), since in itertools.product(changed.items(), (2, 3, 4)):
            other = "{}\n" + "".join(rows) if now is None else first + "".join(now)
            opened = []

            def reopen(path, *how):
                opened.append(path)
                return io.StringIO(text if len(opened) < since else other)
            with self.subTest(name, since=since), on() as (_, chip), contextlib.redirect_stdout(io.StringIO()):
                with mock.patch.object(board, "open", reopen, create=True), mock.patch.object(chip, "load", wraps=chip.load) as load:
                    if now is None:                                                 # the steps are what was checked, and that is what counts
                        self.assertEqual(chip.check("steps.jsonl"), [])
                    else:
                        self.assertRaisesRegex(ValueError, "came as number|SHA-256" if since == 3 else "SHA-256", chip.check, "steps.jsonl")
                self.assertEqual(load.call_count, 5 if now is None else len(now) if since == 4 else 0)
                self.assertEqual(len(opened), 4 if now is None else since)

    def test_conversations(self):
        """The last steps of the check: after the start the board writes the shared registers and sends words, each when the status shows room, and
        the lanes tell what arrived. The clocks in the records depend on how fast the board is, so the same file must do at any speed."""
        talks = bringup.talks()
        file = Path(self.folder.name) / "talks.jsonl"
        file.write_text(bringup.board(talks))
        self.assertEqual([(s["name"], s["status"]) for s in talks], [("words 0", [2, 2, 2]), ("left over", [0, 3, 2]), ("words 1", [2, 2, 2])])
        for how in (dict(hz=4_000_000, skew=100_000), dict(duty=1 / 3), dict(hz=48_000_000, pace=1_500_000)):
            with self.subTest(**how), on(**how) as (_, chip), contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual((chip.check(file), said.getvalue().count("good")), ([], 3), said.getvalue())
        # A step is written down only if the model gives the same answer to hosts of several speeds. One that tells the clock in a value would not be
        timed = ["take A\nnow B\nhost byte A B", "", ""]
        quick, slowly = (bringup.masked(bringup.converse(timed, [(1, 0, 5)], gap, None)) for gap in (3, 61))
        self.assertNotEqual(quick, slowly)
        plain = ["take A\nhost byte A", "", ""]
        self.assertEqual(*(bringup.masked(bringup.converse(plain, [(1, 0, 5)], gap, None)) for gap in (3, 61)))
        self.assertIsNone(bringup.converse(["take A\nhost byte A\nhost byte A\nhost byte A\nhost byte A\nhost byte A", "", ""], [(1, 0, 5)], 3, None))      # a fifth record is lost

    def test_a_conversation_that_goes_wrong_is_noticed(self):
        talks = bringup.talks()
        file = Path(self.folder.name) / "talks.jsonl"
        file.write_text(bringup.board(talks))
        every = [s["name"] for s in talks]

        def check(chip, path=file):
            with contextlib.redirect_stdout(io.StringIO()):
                return chip.check(path)

        with on() as (_, chip):
            send, share, sent = chip.send, chip.share, []
            # a shared register that is not written, in the step that looks at all eight. The step in between reads only register 2
            with mock.patch.object(chip, "share", lambda r, w: None if r == 6 else share(r, w)):
                self.assertEqual(check(chip), ["words 0", "words 1"])
            with mock.patch.object(chip, "share", lambda r, w: None if r == 2 else share(r, w)):
                self.assertEqual(check(chip), every)
            # one bit of one word, the fourth of all words that the board sends
            with mock.patch.object(chip, "send", lambda g, w: send(g, w ^ (0x100 if sent.append(0) or len(sent) == 4 else 0))):
                self.assertEqual(check(chip), ["words 0"])
            # the first two words for each group the other way round: the lanes roll the words into one in the order in which they come
            words, seen, turned = [s for s in talks[0]["say"] if s[0]], {}, []
            for _, g, _ in words:
                i = seen[g] = seen.get(g, -1) + 1
                turned.append([1, g, [w for _, k, w in words if k == g][i ^ 1 if i < 2 else i]])
            turned = dict(talks[0], say=[s for s in talks[0]["say"] if not s[0]] + turned)
            other = Path(self.folder.name) / "turned.jsonl"
            other.write_text(bringup.board([turned]))
            self.assertEqual(check(chip, other), ["words 0"])
            # a word for which there was never room counts, whatever comes back
            with mock.patch.object(chip, "send", lambda g, w: send(g, w) and False):
                self.assertEqual(check(chip), every)
            self.assertEqual(check(chip), [])
            # the bytes of a clock do not count, and all others do
            step = talks[0]
            for at, good in ((1, True), (2, True), (0, False), (3, False), (len(step["answer"]) - 7, True), (len(step["answer"]) - 6, True), (len(step["answer"]) - 5, False), (len(step["answer"]) - 2, False)):
                self.assertEqual(step["mask"][at], 0 if good else 255, at)
                changed = dict(step, answer=step["answer"][:at] + [step["answer"][at] ^ 0x10] + step["answer"][at + 1:])
                other.write_text(bringup.board([changed]))
                self.assertEqual(check(chip, other), [] if good else ["words 0"], at)
            # the 0 that ends the answer counts too: with another byte there the answer is no whole records, and the file is refused (I-159)
            self.assertEqual(step["mask"][-1], 255)
            # I-159, found by Astra: the board took the mask from the file, and one cut short, empty or with a bit cleared let a wrong word pass.
            # The board works it out from the answer now, and a file that says otherwise is refused, however the chip answers
            mask = step["mask"]
            for label, changed in (("short", mask[:25]), ("empty", []), ("a bit cleared", mask[:25] + [0xDF] + mask[26:]), ("longer", mask + [255]),
                                   ("a clock that counts", mask[:1] + [255] + mask[2:])):
                other.write_text(bringup.board([dict(step, mask=changed)]))
                with self.subTest(label), mock.patch.object(chip, "load") as load, self.assertRaises(ValueError):
                    check(chip, other)
                load.assert_not_called()
            # and an answer that is no whole records, for which no mask can be worked out, with its mask or without it. I-167, found by Astra:
            # a mask on a program by itself, or a conversation without one, decided whether clocks counted and whether records were checked
            plain = json.loads(self.file.read_text().splitlines()[1])                  # the first program, by itself
            def without_mask(s):
                line = json.loads(bringup.board([s]).splitlines()[1])
                del line["mask"]
                return bringup.signed([json.dumps(line)])
            for label, broken in (("cut", bringup.board([dict(step, answer=step["answer"][:-1])])), ("cut, no mask", without_mask(dict(step, answer=step["answer"][:1]))),
                                  ("conversation without a mask", without_mask(step))):
                other.write_text(broken)
                with self.subTest(label), mock.patch.object(chip, "load") as load, self.assertRaises(ValueError):
                    check(chip, other)
                load.assert_not_called()
            want = bytes.fromhex(plain["answer"])
            for label, changed in (("a program with the mask of its clocks", dict(plain, mask=board.clocks(want).hex())),
                                   ("and with nothing to say", dict(plain, mask=board.clocks(want).hex(), first=1, say=[])), ("nothing to say and no mask", dict(plain, first=1, say=[])),
                                   ("a program cut to its header", dict(plain, answer=plain["answer"][:2]))):
                other.write_text(bringup.signed([json.dumps(changed)]))
                with self.subTest(label), mock.patch.object(chip, "load") as load, self.assertRaises(ValueError):
                    check(chip, other)
                load.assert_not_called()

    def test_words_records_and_shared_registers(self):
        program = ["more: take A\nget B 5\nhost mask A B\ngoto more", "host byte 7\nhost error 9", "end: sleep 1"]
        with on() as (_, chip):
            chip.load(image(bringup.PINS, program, bringup.IDLE))
            self.assertEqual([r[:3] + r[4:] for r in chip.records()], [(KINDS.index("byte") + 1, 1, 0, (7,)), (KINDS.index("error") + 1, 1, 0, (9,))])
            chip.share(5, 0xBEEF)
            for word in (0x1234, 0xFFFF, 0):
                self.assertTrue(chip.send(0, word))
                (record,) = chip.records()
                self.assertEqual((record[1], record[2], record[4]), (0, 0, (word, 0xBEEF)))
            self.assertEqual(chip.status(0) & 1, 1)
            chip.stop()
            self.assertEqual([chip.status(g) & 1 for g in range(3)], [0, 0, 0])

    def test_an_example_of_the_manual(self):
        """From the text of a program to its records, the way a user goes"""
        text, program = ROOT / "chip/examples/crc8.txt", Path(self.folder.name) / "program.bin"
        with mock.patch.object(sys, "argv", ["run.py", str(text), "--image", str(program)]), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as end:
            run.main()
        self.assertEqual(end.exception.code, 0)
        job = run.parse(text.read_text())
        self.assertTrue(job["want"])
        with on() as (_, chip):
            chip.load(program.read_bytes())
            self.assertTrue(chip.send(0, 0x5A))
            chip.pause(job["clocks"])
            self.assertEqual([(KINDS[r[0] - 1], r[4][0]) for r in chip.records()], job["want"])

    def test_the_file_keeps_the_rules_of_the_manual(self):
        """The watcher (rules.sv) beside the chip while the board plays the conversations and the first programs that this file runs, all 31 with
        ALL=yes. The controls are I-172 and I-173, found by Astra, in a file that was signed again: the board cannot know, the chip looks at fewer
        bits and passes every step, and the watcher names the rule"""
        folder = Path(self.folder.name) / "watched"
        folder.mkdir()
        file, text = folder / "checks.jsonl", bringup.board(self.steps + bringup.talks())

        def watched(text):
            file.write_text(text)
            with rules.on(folder) as (_, chip), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(chip.check(file), [])
            return {name for name, *_ in rules.reported(folder)}
        self.assertEqual(watched(text), set())
        for old, new in (("[0, 0, 12202]", "[0, 8, 12202]"), ('"image": "20', '"image": "60')):
            changed = text.replace(old, new, 1)
            self.assertNotEqual(changed, text)
            with self.subTest(new):
                self.assertEqual(watched(bringup.signed(changed.splitlines()[1:])), {"tag"})

    def test_a_message_that_was_cut_off(self):
        """Only reset helps then, and `wake` does it"""
        with on() as (_, chip):
            chip.put(board.BEGIN)
            for _ in range(99):
                chip.put(0x55)
            chip.put(0x10)
            chip.wake()
            self.assertEqual(self.check(chip)[0], [])

    def test_only_what_the_board_understands(self):
        """The board has no typing, dataclasses or pathlib, and MicroPython cannot unpack a list into another one."""
        tree = ast.parse((ROOT / "chip/board.py").read_text())
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                name = node.module if isinstance(node, ast.ImportFrom) else node.names[0].name
                self.assertIn(name, ("json", "time", "binascii", "hashlib", "ttboard.demoboard", "ttboard.mode"))
            self.assertNotIsInstance(node, (ast.Starred, ast.AnnAssign, ast.NamedExpr, ast.Nonlocal, ast.AsyncFunctionDef))
            self.assertFalse(isinstance(node, ast.Attribute) and node.attr == "hexdigest", "MicroPython's hashlib has only digest")


if __name__ == "__main__":
    unittest.main()
