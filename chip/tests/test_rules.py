"""Do our own host programs keep what the manual asks of a host?

The proofs of the host side (evals/formal) hold for every host, and they showed a few things that a host must not do: 03 anywhere but while reset ends, a
change of uio[7] in the last clocks of reset, a new image while lanes run, a fast read on the clock after a stop. chip/tests/rules.sv watches a running chip
for each of them, and for the rest of what chip/MANUAL.md says under "The host". Here chip/board.py, through the imitation of the demo board's firmware, and
the bytes of chip/host.py go through one conversation each that uses everything they offer. No rule may be broken, the answers must be the right ones, and
the watcher must have counted every word, question and read that the test meant to send. Then each rule is broken on purpose, one step past its limit,
and the watcher must name it. One step inside the limit it must stay silent. Level: RTL.

Not shown here: that a host looks at uo at the right time. The watcher sees only what goes into the chip (I-093)."""

from collections import Counter
import contextlib
import hashlib
import itertools
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from chip import board, bringup, cosim, host
from chip.asm import image
from chip.cosim import MEMORY, RTL, TOOLS
from chip.tests import fake_board
from chip.tests.fake_board import Board

RULES = ROOT / "chip/tests/rules.sv"
PERIOD = 20834                                  # ps, 48 MHz
TALKS = ["more: take A\nget B 5\nhost mask A B\ngoto more", "host byte 7\nhost error 9", "end: sleep 1"]
TELLS = ["host byte 1"]


def build():
    sources = [fake_board.BENCH, RULES, *RTL, MEMORY]
    exe = ROOT / "build/cosim" / f"rules_{hashlib.sha256(b''.join(Path(p).read_bytes() for p in sources)).hexdigest()[:16]}.vvp"
    if not exe.exists():
        exe.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([TOOLS / "iverilog", "-g2012", "-s", "live_tb", "-s", "host_rules", "-o", exe, *map(str, sources)], check=True)
    return exe


whole = cosim.parts                             # (the lines of a report, its last line). A report that is not whole is a ValueError (I-158, I-184)


def said(path):
    """(the rules that were broken, in order and once each; what was watched)"""
    lines, last = whole(path)
    names = [line.split()[0] for line in lines]
    return sorted(set(names), key=names.index), last


def named(folder):
    """Every time a rule was broken in the last run: [(rule, clock)]"""
    return [(line.split()[0], int(line.split()[1])) for line in whole(Path(folder, "rules.txt"))[0]]


def reported(folder):
    """Every line of the last report: (rule, clock, the byte that it shows). A byte of which the simulator does not know every bit stays the
    text that the report has for it, such as "xx" (I-196, found by Astra): some of ui had no value yet when the rule was broken"""
    byte = lambda text: int(text, 16) if re.fullmatch("[0-9a-f]{2}", text) else text
    return [(w[0], int(w[1]), byte(w[2])) for w in (line.split() for line in whole(Path(folder, "rules.txt"))[0])]


def counts(watched):
    """The watcher's last line as {"clocks": 13, "bytes": 1, ...}"""
    return {name: int(number) for number, name in re.findall(r"(\d+) (\w+)", watched)}


@contextlib.contextmanager
def on(folder, **how):
    """(the imitated board, the chip after `find`), watched. The verdict is in folder/rules.txt once this ends"""
    hz = how.pop("hz", 1_000_000)
    b = Board(**{"pace": 0, "exe": build(), "plus": (f"+rules={folder}/rules.txt",), **how})
    try:
        with mock.patch.dict(sys.modules, b.modules()), mock.patch.object(time, "sleep_us", lambda us: b.passes(us * 1_000_000), create=True):
            yield b, board.find(hz=hz)
    finally:
        b.close()


def timed(folder, lines):
    """These lines for chip/tests/live_tb.sv, watched. Returns what the watcher said, and uo wherever a line asked for it: None while it is unknown."""
    sim = subprocess.run([TOOLS / "vvp", "-n", build(), f"+rules={folder}/rules.txt"], input="\n".join([*lines, "4 0 0"]) + "\n", text=True, check=True, capture_output=True)
    uo = [int(line.split()[0], 2) if re.fullmatch(r"[01]{8}", line.split()[0]) else None for line in sim.stdout.splitlines() if re.fullmatch(r"[01xz]{8} [01xz]{8} [01xz]{8}", line)]
    if len(uo) != sum(line == "2 0 0" for line in lines):
        raise ValueError(f"{len(uo)} answers for {sum(line == '2 0 0' for line in lines)} looks at uo")          # I-101: an answer that is not there would shift all the others
    return (*said(f"{folder}/rules.txt"), uo)


def fast(folder, clocks, world=0x7F):
    """One entry for every clock of the chip: (in reset?, uio[7], ui). Returns what the watcher said, and uo as a host sees it on each of these clocks."""
    lines, level = ["1 17 1"] + [f"1 {8 + i} {world >> i & 1}" for i in range(7)], {}
    for n, (reset, strobe, ui) in enumerate(clocks):
        for pin, value in [(16, int(not reset)), (15, strobe)] + [(i, ui >> i & 1) for i in range(8)]:
            if level.get(pin) != value:
                level[pin] = value
                lines.append(f"1 {pin} {value}")
        if n == 0:
            lines += [f"3 {PERIOD // 2} {PERIOD - PERIOD // 2}", f"0 {PERIOD // 2} 0"]      # from here on the inputs change in the middle between two edges
        lines += [f"0 {PERIOD // 4} 0", "2 0 0", f"0 {PERIOD - PERIOD // 4} 0"]             # the host looks a quarter of a clock before the edge
    return timed(folder, lines)


MHZ = 1_000_000                                 # ps. One clock of the chip in `apart`
LONGEST = 2_000_000_000                         # ps. The longest wait in one line for the bench


def apart(folder, changes, end=40, first=3, edges=None):
    """A slow host with a clock of its own: [(when, what, value)], `when` in clocks of the chip and `what` "ui", "strobe", "reset" (1 ends it) or
    "nothing". The chip's clock rises at every whole number, from 1 on. At the start the chip is in reset, ui is `first` and uio[7] is low.
    Changes at one instant are made in the order given, and "nothing" lets the simulator finish with what came before it. "clock" gives the
    clock a new period, in those of the old one, from its next rising edge on: say it in the second half of a period.

    A change at the instant of a clock edge comes after the edge, with or without a "nothing" before it: that is how this bench and this
    simulator order the two (found in the fourth review, when a change to the watcher that should have mattered did not). To try both
    orders, give `edges`: the clock then rises at those times and at no others, and an entry (when, "edge", 0) among the changes says
    where the edge of that instant comes. An edge without such an entry comes before the changes of its instant. The clock stays high
    for a quarter of a clock of the chip after each such edge, or for half the time to the nearest other edge if that is shorter
    (I-134, found by Astra: with a fixed quarter, edges 250 ns apart or closer found the clock still high, and one in two was lost).
    The run lasts through the instant `end`: an edge of `edges` at `end` is made, whether or not a change places it, and one after it is not
    (I-183, found by Astra: only the placed one was). A change after `end` is refused. Without `edges` the last edge is the one
    before `end`, and a change at `end` is refused as well: the bench ends there before or after an edge of its own clock, whichever comes
    first in the simulator, and a change there had moved that (I-195, found by Astra)."""
    lines, now = ["1 17 1", "1 16 0", "1 15 0", *(f"1 {i} {first >> i & 1}" for i in range(8)), f"3 {MHZ // 2} {MHZ // 2}" if edges is None else "3 0 0"], 0
    wait = lambda ps: [f"0 {min(ps - done, LONGEST)} 0" for done in range(0, max(ps, 1), LONGEST)]        # the bench reads a time as a signed 32-bit number
    todo = [(round(when * MHZ), n, what, value) for n, (when, what, value) in enumerate(changes)]
    if [at for at, *_ in todo] != sorted(at for at, *_ in todo):
        raise ValueError("the changes are not in order")
    if any(at > round(end * MHZ) for at, *_ in todo):
        raise ValueError("a change after the end of the run")
    if edges is None and any(at == round(end * MHZ) for at, *_ in todo):
        raise ValueError("a change at the end of the run, where the bench's own clock may or may not have an edge")
    if edges is not None:
        edges = list(edges)                                                     # I-151, found by Astra: an iterator was used up by the first look at it
        if len({round(e * MHZ) for e in edges}) != len(edges):
            raise ValueError("two of the edges fall on the same ps")
        placed = [at for at, _, what, _ in todo if what == "edge"]
        if len(set(placed)) != len(placed):                                     # I-208, found by Astra: the second place was passed over without a word
            raise ValueError("one edge is given two places")
        placed = set(placed)
        if not placed <= {round(e * MHZ) for e in edges}:
            raise ValueError("an edge is placed at a time that is not among the edges")
        rises = sorted({round(e * MHZ) for e in edges})
        high = min([MHZ // 4, *((b - a) // 2 for a, b in zip(rises, rises[1:]))])
        if high < 1:
            raise ValueError("two edges of the clock are less than 2 ps apart")
        todo = sorted(todo + [(round(e * MHZ), -1, "edge", 0) for e in edges if round(e * MHZ) not in placed and round(e * MHZ) <= round(end * MHZ)])
    elif any(what == "edge" for _, _, what, _ in todo):
        raise ValueError("an edge can be placed only with a clock that the test makes: give `edges`")
    for at, _, what, value in todo:
        if at > now or what == "nothing":
            lines += wait(at - now)
        now = at
        if what == "ui":
            lines += [f"1 {i} {value >> i & 1}" for i in range(8)]
        elif what == "clock":
            lines.append(f"3 {round(value * MHZ) // 2} {round(value * MHZ) - round(value * MHZ) // 2}")
        elif what == "edge":
            lines.append(f"5 {high} 0")
        elif what != "nothing":
            lines.append(f"1 {dict(strobe=15, reset=16)[what]} {value}")
    return timed(folder, lines + wait(round(end * MHZ) - now))[:2]


STILL = """`timescale 1ps/1ps
// A board whose inputs have their values from where they are declared: nothing ever changes on ui or uio[7], so there is no change for
// a watcher to see. One MHz, and the clock rises at every whole number of clocks from 1 on
module still_tb;
    reg clk = 0, ena = 1, rst_n = `RST, pin = `PIN;
    reg [7:0] ui = `UI;
    tt_um_lanes chip(.clk(clk), .ena(ena), .rst_n(rst_n), .ui_in(ui), .uio_in({pin, 7'd0}));
    always begin #500000 clk = 0; #500000 clk = 1; end
    initial begin
        `THEN
        #8000000 $finish;
    end
endmodule
"""


def still(folder, ui, pin, out, since=0, then=""):
    """A board that holds `ui` and uio[7] = `pin` from the very start, watched: [(rule, clock, byte)]. Reset ends `out` clocks after the start.
    It is on from the start, or from `since` on if that is given, and then the board starts with reset off, again with nothing that changes.
    `then` is what the board does after that, in Verilog: the names are rst_n, pin and ui, and a time is in ps."""
    bench, exe = Path(folder, "still_tb.sv"), Path(folder, "still.vvp")
    bench.write_text(STILL)
    then = (f"#{round(out * MHZ)} rst_n = 1; " if not since else f"#{round(since * MHZ)} rst_n = 0; #{round(out * MHZ) - round(since * MHZ)} rst_n = 1; ") + then
    subprocess.run([TOOLS / "iverilog", "-g2012", "-s", "still_tb", "-s", "host_rules", "-DCHIP=still_tb.chip", f"-DUI=8'd{ui}", f"-DPIN=1'b{pin}",
                    f"-DRST=1'b{int(bool(since))}", f"-DTHEN={then}", "-o", exe, bench, RULES, *RTL, MEMORY], check=True)
    subprocess.run([TOOLS / "vvp", "-n", exe, f"+rules={folder}/rules.txt"], check=True, capture_output=True)
    return reported(folder)


def beside(when, what, value, first):
    """A change at the instant of a clock edge, for `apart` with `edges`: before the edge if `first`, and after it if not"""
    return [(when, what, value), (when, "edge", 0)] if first else [(when, "edge", 0), (when, what, value)]


RESET = [(True, 0, 0)] * 3
talk = lambda pairs: [(False, int(is_data), byte) for is_data, byte in pairs]
idle = lambda n: [(False, 0, 0)] * n
command = lambda byte: [(False, 0, byte)]


def slowly(pairs, strobe=0, hold=6):
    """The same talk from a slow host that keeps to the manual: the byte, then the change, then `hold` clocks"""
    out = []
    for byte in host.slow(pairs):
        out.append((False, strobe, byte))
        strobe ^= 1
        out += [(False, strobe, byte)] * hold
    return out


SLOW_IN = [(True, 0, 3)] * 3 + [(False, 0, 3)] * 4


def told(stream):
    """The records in the bytes that reads returned, where a 0 in place of a header means that nothing waited: [(group, lane, values)]"""
    out, i = [], 0
    while i < len(stream):
        size = 0 if not stream[i] else 7 if stream[i] & 0x80 else 5
        if size and i + size <= len(stream):
            out.append((stream[i] >> 2 & 3, stream[i] & 3, tuple(stream[k] | stream[k + 1] << 8 for k in range(i + 3, i + size, 2))))
        i += size or 1
    return out


class Rules(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def program(self, text=TALKS):
        return image(bringup.PINS, text, bringup.IDLE)

    # ---------------------------------------------------------------- our hosts
    def test_the_board_keeps_every_rule(self):
        """Everything chip/board.py can do, at three speeds of the board, also after a reset with uio[7] left high and in the middle of a message"""
        for how in (dict(), dict(hz=4_000_000, skew=100_000), dict(hz=48_000_000, pace=1_500_000)):
            with self.subTest(**how):
                got = []
                with on(self.folder, **how) as (_, chip):
                    chip.load(self.program())
                    got.append(chip.records())
                    chip.share(5, 0xBEEF)
                    self.assertTrue(chip.send(0, 0x1234))
                    got.append(chip.records())
                    chip.load(self.program(TELLS))              # a second image while the first runs
                    got.append(chip.records())
                    self.assertEqual(chip.status(0) & 2, 2)
                    chip.put(0x00)                              # a message is cut off after one or two bytes, so that uio[7] is left high
                    if not chip.strobe:
                        chip.put(0x00)
                    self.assertEqual(chip.strobe, 1)
                    chip.wake()
                    chip.load(self.program())
                    got.append(chip.records())
                    chip.stop()
                    self.assertEqual(chip.status(0) & 1, 0)
                # what came back says that the word and the shared register arrived, and not only that nothing was named
                self.assertEqual([[(r[1], r[2], r[4]) for r in records] for records in got],
                                 [[(1, 0, (7,)), (1, 0, (9,))], [(0, 0, (0x1234, 0xBEEF))], [(0, 0, (1,))], [(1, 0, (7,)), (1, 0, (9,))]])
                broken, watched = said(f"{self.folder}/rules.txt")
                self.assertEqual(broken, [], watched)
                seen = counts(watched)
                self.assertEqual((seen["words"], seen["shares"], seen["asks"], seen["records"]), (1, 1, 3, 6), watched)
                self.assertEqual(seen["reads"], sum(len(records) + 1 + sum(3 + 2 * len(r[4]) for r in records) - len(records) for records in got), watched)
                self.assertGreater(seen["bytes"], 150, watched)

    def test_the_fast_host_keeps_every_rule(self):
        """chip/host.py: load, words, shared registers, reads and status on every clock, a second load on top of the first, and a stop"""
        asks = [(False, host.STATUS), (False, host.READ)] * 12
        pairs = host.load(self.program()) + asks + host.share(5, 0xBEEF) + host.send(0, 0x1234) + asks + host.load(self.program(TELLS)) + asks + [(False, host.CLEAR), (False, 0)] + asks
        broken, watched, uo = fast(self.folder, RESET + talk(pairs))
        self.assertEqual(broken, [], watched)
        answers = [byte for (is_data, sent), byte in zip(pairs, uo[len(RESET):]) if not is_data and sent == host.READ]
        self.assertEqual(told(answers), [(1, 0, (7,)), (1, 0, (9,)), (0, 0, (0x1234, 0xBEEF)), (0, 0, (1,))])
        seen = counts(watched)
        self.assertEqual((seen["words"], seen["shares"], seen["asks"], seen["reads"], seen["records"]), (1, 1, 48, 48, 4), watched)

    def test_a_slow_host_by_the_manual_keeps_every_rule(self):
        """The least that the manual allows: 03 from two clocks before the end of reset until four after it, the byte one clock before the change,
        four clocks until the next byte, five from change to change. It asks for the status before its word, as the manual's table says
        (I-127, found by Astra: it did not), and the answer shows room."""
        before = host.load(self.program()) + [(False, host.READ)] * 12 + [(False, host.STATUS)]
        pairs = before + host.send(0, 7) + [(False, host.STATUS)] + host.load(self.program(TELLS)) + [(False, host.READ)] * 6
        clocks = [(True, 0, 0)] + SLOW_IN[1:] + slowly(pairs, hold=4)
        broken, watched, uo = fast(self.folder, clocks)
        self.assertEqual(broken, [], watched)
        seen = counts(watched)
        self.assertEqual((seen["words"], seen["asks"], seen["reads"], seen["records"]), (1, 2, 18, 4), watched)
        # I-140, found by Astra: this looked one clock earlier, 3.25 clocks after the change of uio[7], and the manual promises the answer
        # after four. Now 4.25 clocks after it: the first byte of the word is on ui, and uio[7] has not changed for it yet
        at = len(SLOW_IN) + 5 * len(before)
        self.assertEqual(clocks[at - 5][1] != clocks[at - 4][1] == clocks[at][1], True, "the change of uio[7] for the question, four clocks before")
        self.assertEqual((clocks[at - 1][2], clocks[at][2]), (0x80 | host.STATUS, 0), "the question still, and then the first byte of the word, for group 0")
        self.assertEqual(uo[at] & 2, 2, "room")

    # ---------------------------------------------------------------- each rule, broken on purpose
    def breaks(self, rule, clocks, then=()):
        """This rule is the first that the watcher names, and nothing else but what follows from it"""
        broken, watched, uo = fast(self.folder, clocks)
        self.assertEqual(broken, [rule, *then], watched)
        return uo

    def keeps(self, clocks):
        broken, watched, uo = fast(self.folder, clocks)
        self.assertEqual(broken, [], watched)
        return uo

    def test_03_anywhere_but_on_the_first_clock(self):
        loaded = talk(host.load(self.program()))
        self.breaks("slow_way_in", RESET + loaded[:12] + command(3) + loaded[12:])
        whole = host.load(self.program())
        self.breaks("slow_way_in", SLOW_IN + slowly(whole) + slowly([(False, 3)], strobe=len(whole) % 2))      # 83 from a slow host
        ask = slowly([(False, host.STATUS)])
        uo = self.breaks("slow_way_in", RESET + idle(1) + [(False, 0, 3)] * 4 + ask)                             # one clock late. The chip gets in all the same
        self.assertEqual(uo[-1], 0x02)
        # 03 through reset and gone on the first clock: had the edge before seen the end of reset, the chip would be slow (I-115)
        self.breaks("first_clock", [(True, 0, 3)] * 3 + idle(1) + [(False, 0, 3)] * 4 + ask, then=["slow_way_in"])
        # I-084: uio[7] high through reset, 03 one clock late and for one clock only. The chip stays fast, and the question gets no answer
        uo = self.breaks("first_clock", [(True, 1, 3)] * 3 + idle(1) + [(False, 0, 3)] + [(False, 0, 0xF0)] * 4 + [(False, 1, 0xF0)] * 5, then=["slow_way_in", "command_unknown"])
        self.assertEqual(uo[-1], 0x00)

    def test_the_first_clock_after_reset(self):
        """I-096. Reset has no synchroniser, so a board that lets go of it close to a clock edge can leave the chip with half of what was sent
        on that clock. 00, 01 and 02 leave nothing behind either way (evals/formal/claude/release.py), and 10 and data are named."""
        loaded = talk(host.load(self.program(TELLS)))
        for first in (host.CLEAR, 0, host.START):
            uo = self.keeps(RESET + command(first) + loaded + idle(8) + command(host.READ) * 5)
            self.assertEqual(told(uo[-5:]), [(0, 0, (1,))])
        self.breaks("first_clock", RESET + loaded[1:])                                                         # 10 at once, without the 01 before it
        self.breaks("first_clock", RESET + [(False, 1, 0)] + loaded)                                           # a data byte
        self.breaks("first_clock", RESET + [(False, 1, 0x10)] + loaded)
        self.keeps(RESET + idle(1) + loaded[1:])                                                               # one clock later, 10 is as good as any
        for ask in (host.READ, host.STATUS):
            self.breaks("first_clock", RESET + command(ask))
            self.keeps(RESET + idle(1) + command(ask))
        # every byte there is as a command on that clock, each after a reset of its own. 03 asks for the slow way in and has its own rules
        codes = [c for c in range(256) if c != 3]
        fast(self.folder, [clock for c in codes for clock in RESET + command(c)])
        self.assertEqual({codes[(clock - 3) // 4] for rule, clock in named(self.folder) if rule == "first_clock"}, set(codes) - {0, 1, 2})
        self.assertEqual({rule for rule, _ in named(self.folder)}, {"first_clock", "command_unknown"})
        # I-192, found by Astra: 81 on the first clock is no 01. The line shows it, and not the 00 of the clock before
        fast(self.folder, RESET + command(0x81) + idle(1))
        self.assertEqual(reported(self.folder), [("first_clock", 3, 0x81), ("command_unknown", 3, 0x81)])
        # The codes of a slow host are no commands from a fast one: 81 is no stop before a read, 90 no image in a run, and 80 and 83 are bytes
        # that the chip takes, where 00 and 03 are not counted
        def alone(clocks, codes):
            broken, watched, _ = fast(self.folder, clocks)
            self.assertEqual((broken, [byte for *_, byte in reported(self.folder)]), (["command_unknown"], codes))
            return counts(watched)["bytes"]
        alone(RESET + idle(1) + command(0x81) + command(host.READ) + idle(1), [0x81])
        self.assertEqual(alone(RESET + idle(1) + command(0x80) + command(0x83) + idle(1), [0x80, 0x83]) - counts(fast(self.folder, RESET + idle(4))[1])["bytes"], 2)
        alone(RESET + command(host.CLEAR) + loaded + idle(8) + command(0x90) + idle(4), [0x90])
        # I-133, found by Astra: the line shows the byte that broke the rule. 10 on the last clock that saw reset and 00 after it: the 10.
        # The other way round: the 10 again. Both wrong: the later one. And uio[7] high on the last clock of reset: the byte of that clock
        for changes, byte in (([(2.6, "ui", 0x10), (3.5, "reset", 1), (3.6, "ui", 0)], 0x10), ([(3.5, "reset", 1), (3.6, "ui", 0x10), (4.6, "ui", 0)], 0x10),
                              ([(2.6, "ui", 0x10), (3.5, "reset", 1), (3.6, "ui", 0x60), (4.6, "ui", 0)], 0x60),
                              ([(2.6, "ui", 0x02), (2.6, "strobe", 1), (3.5, "reset", 1), (3.6, "ui", 0), (3.6, "strobe", 0)], 0x02)):
            apart(self.folder, changes, first=0)
            self.assertEqual(reported(self.folder), [("first_clock", 3, byte)], changes)

    def test_the_last_clock_of_reset(self):
        """I-115, found by Astra. A host that is out of step with the clock cannot know which edge is the first after reset. If the edge
        before it sees the end of reset too, the chip acts on what was on the pins then. So that byte has to be 00, 01 or 02 as well."""
        loaded = talk(host.load(self.program(TELLS)))
        for last in (0, host.CLEAR, host.START):
            uo = self.keeps(RESET[:2] + [(True, 0, 0)] + [(True, 0, last)] + loaded + idle(8) + command(host.READ) * 5)
            self.assertEqual(told(uo[-5:]), [(0, 0, (1,))])
        self.breaks("first_clock", RESET + [(True, 0, host.BEGIN)] + loaded)                                 # 10 one clock early
        self.breaks("first_clock", RESET + [(True, 1, 0)] + loaded)                                          # uio[7] still high: a data byte
        self.breaks("first_clock", RESET + [(True, 0, 3)] + loaded)                                          # 03, and then no slow way in
        self.breaks("first_clock", RESET + [(True, 0, host.READ)] + loaded)
        self.keeps(RESET + [(True, 0, host.BEGIN)] + [(True, 0, 0)] + loaded)                                # two clocks before the end it does not matter
        # every byte there is on that clock, each in a reset of its own, with 00 after it
        codes = list(range(256))
        fast(self.folder, [clock for c in codes for clock in RESET + [(True, 0, c)] + idle(1)])
        self.assertEqual({codes[(clock - 4) // 5] for rule, clock in named(self.folder)}, set(codes) - {0, 1, 2})
        self.assertEqual({rule for rule, _ in named(self.folder)}, {"first_clock"})
        # the same host with a clock of its own. Reset ends just after an edge or just before it, and the chip is fast or slow accordingly
        def visit(end, before):
            changes = [(end, "reset", 1), (4.5, "ui", 0)] + [(5.5 + n, what, value) for n, (_, pin, ui) in enumerate(loaded + idle(8)) for what, value in (("strobe", pin), ("ui", ui))]
            return apart(self.folder, changes, end=5.5 + len(loaded) + 12, first=before)
        self.assertEqual(visit(4.000001, 3)[0], ["first_clock"])                                             # the edge at 4 sees reset, and the chip stays fast
        self.assertEqual(visit(3.999999, 3)[0][:1], ["way_in_short"])                                        # that edge sees its end, and the chip is slow
        self.assertNotEqual(visit(4.000001, 3)[1], visit(3.999999, 3)[1])
        self.assertEqual(visit(4.000001, 0), ([], visit(3.999999, 0)[1]))                                    # with 00 held before, both ways are the same

    def test_a_reset_of_fewer_than_three_clocks(self):
        """I-097. One clock of reset stops the chip, and on the clock after it the record of the run before is still there to read. After two
        clocks it is gone. With a reset that begins and ends close to a clock edge two clocks are not sure, so the manual asks for three."""
        loaded = talk(host.load(self.program(TELLS)))
        uo = self.breaks("reset_short", RESET + loaded + idle(8) + [(True, 0, 0)] + command(host.READ), then=["first_clock"])
        self.assertEqual(uo[-1], 0x10)                                                                         # the header of the record of the run before
        uo = self.breaks("reset_short", RESET + loaded + idle(8) + [(True, 0, 0)] * 2 + command(host.READ), then=["first_clock"])
        self.assertEqual(uo[-1], 0)
        uo = self.breaks("first_clock", RESET + loaded + idle(8) + RESET + command(host.READ))
        self.assertEqual(uo[-1], 0)
        self.breaks("reset_short", RESET[:2] + loaded)                                                         # the first reset of all
        # a reset with a clock of its own: 2.4 clocks of the chip see two edges, 3.1 see three
        entry = [(3.5, "reset", 1), (9, "strobe", 1)]
        self.assertEqual(apart(self.folder, entry + [(15.3, "reset", 0), (15.3, "ui", 3), (15.3, "strobe", 0), (17.7, "reset", 1)])[0], ["reset_short"])
        self.assertEqual(apart(self.folder, entry + [(15.3, "reset", 0), (15.3, "ui", 3), (15.3, "strobe", 0), (18.4, "reset", 1)])[0], [])

    def test_a_reset_is_measured_in_time_and_not_in_edges(self):
        """I-109, found by Astra. Three periods from the instant at which reset begins to the instant at which it ends. Two resets of the
        same length get the same verdict wherever the clock's edges fall in them."""
        def second(begin, end, *more):
            return apart(self.folder, [(3.5, "reset", 1), (begin, "reset", 0), *more, (end, "reset", 1)], first=0)[0]
        for begin, end in ((8.8, 11.2), (8.1, 10.5), (8.999999, 11.000001), (8.5, 11.499999), (8.2, 8.4), (8.0, 9.0)):
            self.assertEqual(second(begin, end), ["reset_short"], (begin, end))                 # 8.8 to 11.2 has three edges in it, 8.2 to 8.4 none
        for begin, end in ((8.5, 11.5), (8.1, 11.1), (8.999999, 11.999999), (8.0, 11.0), (8.2, 14.9)):
            self.assertEqual(second(begin, end), [], (begin, end))
        # exactly three periods that begin and end on an edge: on which side of each edge the reset changes does not matter. The clock is
        # made by the test here, because with a clock that runs by itself this bench puts every change after the edge of its instant
        clock = range(1, 40)
        for begins in (True, False):
            for ends in (True, False):
                edged = lambda begin, end, first=0: apart(self.folder, [(3.5, "reset", 1), *beside(begin, "reset", 0, begins), *beside(end, "reset", 1, ends)], first=first, edges=clock)[0]
                self.assertEqual(edged(8.0, 11.0), [], (begins, ends))
                self.assertEqual(edged(8.0, 10.0), ["reset_short"], (begins, ends))
                self.assertEqual(edged(8.0, 11.0, first=3), [], (begins, ends))                 # with 03 held all the time, and so into the slow way a second time
        for ends in (True, False):                                                               # the first reset of all: 3 periods, with 03 held and without
            for first in (3, 0):
                self.assertEqual(apart(self.folder, beside(3.0, "reset", 1, ends), first=first, edges=clock)[0], [], (ends, first))
                self.assertEqual(apart(self.folder, beside(2.0, "reset", 1, ends), first=first, edges=clock)[0], ["reset_short"], (ends, first))
        self.assertEqual(apart(self.folder, [(3.0, "reset", 1)])[0], [])
        self.assertEqual(apart(self.folder, [(2.999999, "reset", 1)], first=0)[0], ["reset_short"])
        # I-114: a reset that no edge saw at all. The chip is in no known state, and the length of the reset is all that is judged
        for first in (3, 0):
            for end in (1.5, 2.5, 12):
                self.assertEqual(apart(self.folder, [(0.2, "reset", 1), (0.4, "strobe", 1)], first=first, end=end)[0], ["reset_short"], (first, end))
                self.assertEqual(named(self.folder), [("reset_short", 1 if end < 2 else 2)])    # said once two edges have told the period, not at the end
        # I-119, found by Astra: every reset gets a line of its own, also several that end before two clock edges have told the period
        for pulses, lines in (([(0.2, 1), (0.4, 0), (0.6, 1)], 2), ([(0.2, 1), (0.4, 0), (0.6, 1), (0.8, 0), (1.6, 1)], 3), ([(0.2, 1), (0.4, 0), (4.4, 1)], 1),
                              ([(3.5, 1), (4.2, 0), (4.4, 1), (4.6, 0), (4.8, 1)], 2)):
            for end in (1.8, 12):                                                               # at the end of a run without two edges, and with them
                if end > pulses[-1][0]:
                    apart(self.folder, [(at, "reset", level) for at, level in pulses], first=0, end=end)
                    self.assertEqual([rule for rule, _ in named(self.folder)], ["reset_short"] * lines, (pulses, end))
        # I-132, found by Astra: each line shows what was on ui when its own reset ended, also when the verdict had to wait for the clock,
        # and not the byte that came later
        for end in (0.9, 4.5):
            apart(self.folder, [(0.2, "reset", 1), (0.4, "reset", 0), (0.45, "ui", 0xA2), (0.6, "reset", 1), (0.65, "ui", 0x33)], first=0x91, end=end)
            self.assertEqual([(rule, byte) for rule, _, byte in reported(self.folder)], [("reset_short", 0x91), ("reset_short", 0xA2)], end)
        apart(self.folder, [(3.5, "reset", 1), (4.2, "reset", 0), (4.3, "ui", 0x44), (4.4, "reset", 1), (4.5, "ui", 0x55), (4.6, "ui", 0)], first=0)
        self.assertEqual([(rule, byte) for rule, _, byte in reported(self.folder)], [("reset_short", 0x44)])

    def test_a_clock_that_changes_its_speed(self):
        """I-118, found by Astra. The watcher counts its times in periods of the clock, so it says when a period is not as long as the one
        before it, wherever a time is judged: while reset is on, in the period in which reset ends, and for a host that asked for the slow
        way in or got in. What else it says is then the same whichever of a clock edge and the end of reset the simulator takes first."""
        def both(edges, end):
            """A second reset from 4 to `end`, with the clock edge at `end` before the end of reset and after it. The clock is made by the test"""
            out = []
            for first in (True, False):
                apart(self.folder, [(3.5, "reset", 1), (4.0, "edge", 0), (4.0, "reset", 0), *beside(end, "reset", 1, not first)], first=0, edges=edges)
                out.append(named(self.folder))
            self.assertEqual(out[0], out[1])
            return [rule for rule, _ in out[0]]
        # clock edges at 4, 5, 6 and 8, reset from 4 to 8: four periods of the old clock, two of the new one
        self.assertEqual(both([1, 2, 3, 4, 5, 6, *range(8, 40, 2)], 8.0), ["clock_changed", "reset_short"])
        # edges at 4, 6 and 7, reset from 4 to 7: one period is long and one short, and only the clock is named, twice
        self.assertEqual(both([1, 2, 3, 4, 6, *range(7, 40)], 7.0), ["clock_changed"] * 2)
        self.assertEqual(both(range(1, 40), 8.0), [])                                           # the same reset with a clock that keeps its speed
        # the same with a clock that runs by itself, where the edge comes first
        apart(self.folder, [(3.5, "reset", 1), (4.0, "reset", 0), (5.7, "clock", 2), (8.0, "reset", 1)], first=0)
        self.assertEqual([rule for rule, _ in named(self.folder)], ["clock_changed", "reset_short"])
        # the period in which reset ends: edges at 1, 2, 3 and 5, reset until 3.5
        self.assertEqual(apart(self.folder, [(2.7, "clock", 2), (3.5, "reset", 1)], first=0)[0], ["clock_changed"])
        # a fast host long after reset may change its clock: no time is judged there. A slow host may not
        self.assertEqual(apart(self.folder, [(3.5, "reset", 1), (9.7, "clock", 2), (19.7, "clock", 0.5)], first=0)[0], [])
        apart(self.folder, [(3.5, "reset", 1), (9.7, "clock", 2), (19.7, "clock", 0.5)])
        self.assertEqual([rule for rule, _ in named(self.folder)], ["clock_changed"] * 2)
        # a host that asked for the slow way in and never got in, and a chip that turned slow without being asked on the first clock
        self.assertEqual(apart(self.folder, [(0.5, "strobe", 1), (3.5, "reset", 1), (9.7, "clock", 2)])[0], ["strobe_in_reset", "clock_changed"])
        self.assertEqual(apart(self.folder, [(3.5, "reset", 1), (4.5, "ui", 3), (9.7, "clock", 2)], first=0)[0], ["slow_way_in", "clock_changed"])
        # I-130, found by Astra: reset counts for a period of the clock if it was on between the two edges, and what it does at the
        # instant of an edge belongs to the period on the other side of it, whichever the simulator takes first. The clock is slower
        # from the edge at 4 on. A reset that ends at 4, or begins at 6, has one speed all through and is not named. One that ends
        # at 6, or begins at 4, has the change in it
        slower = [1, 2, 3, 4, *range(6, 40, 2)]
        for first in (True, False):
            self.assertEqual(apart(self.folder, beside(4, "reset", 1, first), first=0, edges=slower)[0], [], first)
            self.assertEqual(apart(self.folder, [(3.5, "reset", 1), *beside(6, "reset", 0, first), (12.5, "reset", 1)], first=0, edges=slower)[0], [], first)
            self.assertEqual(apart(self.folder, beside(6, "reset", 1, first), first=0, edges=slower)[0], ["clock_changed"], first)
            self.assertEqual(apart(self.folder, [(3.5, "reset", 1), *beside(4, "reset", 0, first), (12.5, "reset", 1)], first=0, edges=slower)[0], ["clock_changed"], first)
        # I-131, found by Astra: a first edge at time 0 is an edge. The clock gets faster at 2, while reset is on
        for shift in (0, 0.1):
            apart(self.folder, [(3.5 + shift, "reset", 1)], first=0, edges=[e + shift for e in (0, 2, 3, 4, 5, 6, 7)], end=9)
            self.assertEqual(named(self.folder), [("clock_changed", 2)], shift)

        # I-147, found by Astra: reset ends at the very instant of an edge and the clock is faster or slower from then on. The edge after
        # it is the one that sees the slow way in, and its period belongs to the host's times, in both orders. A fast host has no times
        for first, step, byte in itertools.product((False, True), (0.5, 2), (0x03, 0x00)):
            edges = [*range(1, 9), *(8 + k * step for k in range(1, 24))]
            apart(self.folder, beside(8, "reset", 1, first), first=byte, edges=edges, end=20)
            self.assertEqual("clock_changed" in [rule for rule, *_ in reported(self.folder)], byte == 0x03, (first, step, byte))
        apart(self.folder, beside(8, "reset", 1, False), first=0x83, edges=[*range(1, 9), *range(10, 20, 2)], end=20)       # 83 there is no way in
        self.assertEqual({(rule, shown) for rule, _, shown in reported(self.folder)}, {("first_clock", 0x83), ("command_unknown", 0x83)})

        # I-177, found by Astra: the clock changes its speed while a fast host talks, between two resets. It may. Then reset begins again and
        # 03 comes to ui, both at the instant of the edge that ends the first period at the new speed. The 03 waits there for the slow way
        # in, and is none yet. In every order in which reset is on before that edge, nothing is broken
        for step, first, order in itertools.product((1, 2, 3), (False, True), ("rwe", "rew", "wre")):
            at = 8 + step
            actions = dict(w=("ui", 3), r=("reset", 0), e=("edge", 0))
            again = [event for c in order for event in ((at, *actions[c]), (at, "nothing", 0))]
            moves = [*beside(8, "reset", 1, first), *again, (at + 4 * step + .25, "reset", 1), (at + 9 * step, "ui", 0xF0), (at + 9 * step + .5, "strobe", 1)]
            broken, watched = apart(self.folder, moves, first=0, edges=[*range(1, 9), *range(at, at + 20 * step, step)], end=at + 16 * step)
            self.assertEqual((broken, counts(watched)["asks"]), ([], 1), (step, first, order))

    def test_the_way_in_one_step_past_each_limit(self):
        """From 2 clocks before the end of reset until 4 clocks after it: ui at 03 and uio[7] low. Each end of both, kept and missed by one clock."""
        ask = slowly([(False, host.STATUS)])
        self.assertEqual(self.keeps([(True, 0, 0), (True, 0, 3), (True, 0, 3)] + [(False, 0, 3)] * 4 + ask)[-1], 0x02)
        self.assertEqual(self.keeps([(True, 1, 3), (True, 0, 3), (True, 0, 3)] + [(False, 0, 3)] * 4 + ask)[-1], 0x02)
        self.keeps(SLOW_IN + [(False, 1, 3)] * 6)                                                                # uio[7] moves on the fifth clock, with 03 as data
        self.breaks("way_in_short", [(True, 0, 0), (True, 0, 0), (True, 0, 3)] + [(False, 0, 3)] * 4 + ask)     # 03 only on the last clock of reset
        self.breaks("way_in_short", RESET + [(False, 0, 3)] * 4 + ask)                                           # 03 only when reset has ended
        self.breaks("way_in_short", [(True, 0, 3)] * 3 + [(False, 0, 3)] * 3 + ask)                              # 03 gone on the fourth clock
        self.breaks("way_in_short", [(True, 0, 3)] * 3 + [(False, 0, 3)] + [(False, 0, 0xF0)] * 4 + ask[1:])    # 03 gone on the second
        # uio[7] high on the last clock of reset only: the chip counts two bytes that nobody sent, and the question is lost (I-072)
        uo = self.breaks("strobe_in_reset", [(True, 0, 3), (True, 0, 3), (True, 1, 3)] + [(False, 0, 3)] * 4 + ask)
        self.assertEqual(uo[-1], 0x00)
        self.assertEqual(counts(said(f"{self.folder}/rules.txt")[1])["bytes"], 3)
        # high on the clock before that only, or until reset ends: the chip gets in one or two clocks later, and the manual forbids it all the same
        # The way in on the second clock is not named a second time, because a host by the manual can get that too (below)
        for before, then in (([(True, 0, 3), (True, 1, 3), (True, 0, 3)], []), ([(True, 1, 3)] * 3, ["slow_way_in"])):
            uo = self.breaks("strobe_in_reset", before + [(False, 0, 3)] * 4 + ask, then=then)
            self.assertEqual(uo[-1], 0x02)
        # I-117, found by Astra: uio[7] falls exactly 2 clocks before the end of reset, and both instants are clock edges. The chip may take
        # the old level at the first and the end of reset at the second. Then it gets in one clock later, and the host kept every rule
        for fall in (True, False):                                                                              # uio[7] falls before the edge of that instant, or after it
            for end in (True, False):
                changes = [(0.5, "strobe", 1), *beside(2.0, "strobe", 0, fall), *beside(4.0, "reset", 1, end), (8.1, "ui", 0xF0), (8.5, "strobe", 1)]
                broken, watched = apart(self.folder, changes, edges=range(1, 40))
                self.assertEqual((broken, counts(watched)["asks"]), ([], 1), (fall, end, watched))             # the chip is slow: it took F0 for a question
        # one picosecond later the fall is too late, on whichever side of the edge reset ends
        for end in (True, False):
            changes = [(0.5, "strobe", 1), (2.000001, "strobe", 0), *beside(4.0, "reset", 1, end), (8.1, "ui", 0xF0), (8.5, "strobe", 1)]
            self.assertEqual(apart(self.folder, changes, edges=range(1, 40))[0], ["strobe_in_reset"], end)
        # M-0607: high until reset ends, and 03 for one clock after it. The chip never gets in
        uo = self.breaks("strobe_in_reset", [(True, 1, 3)] * 3 + [(False, 0, 3)] + [(False, 0, 0xF0)] * 4 + ask[1:], then=["way_in_short", "command_unknown"])
        self.assertEqual(uo[-1], 0x00)
        self.breaks("strobe_at_entry", [(True, 0, 3)] * 3 + [(False, 0, 3)] * 3 + [(False, 1, 3)] * 6)          # uio[7] moves on the fourth clock
        self.breaks("strobe_at_entry", [(True, 0, 3)] * 3 + [(False, 0, 3)] * 2 + [(False, 1, 3)] * 6)
        self.breaks("strobe_in_reset", [(True, 1, 3)] * 3 + [(False, 1, 3)] * 6)                                 # never low at all
        # I-141, found by Astra: what uio[7] does between the end of reset and the first clock counts like what it does after that
        # clock. High through the end of reset and low after it breaks both rules, and a pulse is two changes. The first clock is at 4
        for at in (3.6, 4.2):
            apart(self.folder, [(0.2, "strobe", 1), (3.5, "reset", 1), (at + 0.01, "strobe", 0)])
            self.assertEqual([rule for rule, _ in named(self.folder) if rule != "slow_way_in"], ["strobe_in_reset", "strobe_at_entry"], at)
            apart(self.folder, [(3.5, "reset", 1), (at, "strobe", 1), (at + 0.01, "strobe", 0)])
            self.assertEqual([rule for rule, _ in named(self.folder)], ["strobe_at_entry"] * 2, at)
        apart(self.folder, [(3.5, "reset", 1), (3.6, "strobe", 1), (3.7, "strobe", 0), (3.8, "strobe", 1), (3.9, "strobe", 0), (4.2, "strobe", 1), (4.3, "strobe", 0)])
        self.assertEqual([rule for rule, _ in named(self.folder)], ["strobe_at_entry"] * 6)
        # the same for ui: 03 that comes only after reset has ended was not there in time and changed after it, and one that goes away
        # and comes back before the first clock changed twice
        for changes, first in (([(3.5, "reset", 1), (3.6, "ui", 3)], 0), ([(3.5, "reset", 1), (3.6, "ui", 0), (3.7, "ui", 3)], 3)):
            apart(self.folder, changes, first=first)
            self.assertEqual([rule for rule, _ in named(self.folder)], ["way_in_short"] * 2, changes)
        # a reset in between starts the count again: what moved after the first end of reset, which no clock saw, is not held against
        # the second, and the same pulse after the second is
        again = [(3.5, "reset", 1), (3.6, "strobe", 1), (3.7, "strobe", 0), (3.8, "reset", 0), (9.5, "reset", 1)]
        self.assertEqual(apart(self.folder, again)[0], [])
        apart(self.folder, again + [(9.6, "strobe", 1), (9.7, "strobe", 0)])
        self.assertEqual([rule for rule, _ in named(self.folder)], ["strobe_at_entry"] * 2)

    def test_a_new_image_on_top_of_a_run(self):
        loaded = talk(host.load(self.program()))
        self.breaks("image_in_run", RESET + loaded + idle(4) + loaded[1:], then=["tag", "no_room"])             # without the 01. The image is then taken for messages
        ended = talk(host.load(self.program(["", "", ""])))
        uo = self.breaks("image_in_run", RESET + ended + idle(8) + command(host.STATUS) + ended[1:], then=["tag", "no_room"])   # I-093: no lane runs any more
        self.assertEqual(uo[len(RESET + ended) + 8] & 1, 0)
        self.keeps(RESET + loaded + idle(4) + loaded)
        self.breaks("image_in_run", SLOW_IN + slowly(host.load(self.program()) + [(False, host.BEGIN)]))         # 90 from a slow host
        again = talk(host.load(self.program(TELLS)))
        uo = self.keeps(RESET + loaded[:9] + again[1:] + idle(8) + command(host.READ) * 5)                       # 10 in the middle of an image begins it again
        self.assertEqual(told(uo[-5:]), [(0, 0, (1,))])

    def test_a_read_on_the_clock_after_a_stop(self):
        loaded = talk(host.load(self.program(TELLS)))
        for ask in (host.READ, host.STATUS):
            self.breaks("read_after_clear", RESET + loaded + idle(4) + command(host.CLEAR) + command(ask))
            self.keeps(RESET + loaded + idle(4) + command(host.CLEAR) + idle(1) + command(ask))
            self.breaks("read_after_clear", RESET + loaded + idle(4) + command(host.CLEAR) * 2 + command(ask))  # a second 01 is a 01 too (I-086)
            # I-125, found by Astra: 01 as the last byte of a word is data, and a question right after it is in order
            self.keeps(RESET + loaded + idle(4) + talk(host.send(0, 0x0123)) + command(ask))
            self.keeps(RESET + loaded + idle(4) + talk(host.share(1, 0x0100)) + command(ask))
        # after a reset of three clocks or more nothing is left to read, and the first clock has a rule of its own (I-091)
        # I-108, found by Astra: a slow host has its next byte on ui long before the chip takes it. 81, and F0 on the pins one clock after
        # the chip took the 81, at any instant around that edge
        for when in (12.999999, 13.0, 13.000001, 13.4):
            for first in (True, False):                                                           # at 13.0: before the clock edge of that instant, and after it
                changes = [(3.5, "reset", 1), (7.5, "ui", 0x81), (9, "strobe", 1), *(beside(when, "ui", 0xF0, first) if when == 13.0 else [(when, "ui", 0xF0)]), (14, "strobe", 0)]
                early = ["byte_moved"] * (when < 13)                                              # held for less than four clocks: that, and nothing about the stop
                self.assertEqual(apart(self.folder, changes, edges=range(1, 40)), (early, f"watched 39 clocks, 2 bytes, 0 records, 0 words, 0 shares, 0 reads, 1 asks, {len(early)} broken"), (when, first))
        self.assertEqual(apart(self.folder, [(3.5, "reset", 1), (7.5, "ui", 0x81), (8.1, "strobe", 1), (11.6, "ui", 0xF0)])[0], ["byte_moved"])   # too early, and never taken
        # a slow host that is quick enough has broken the five clocks between changes first
        quick = SLOW_IN + [(False, 0, 0x81), (False, 1, 0x81)] + [(False, 0, 0x81)] * 2 + [(False, 0, 0xF0)] * 6       # uio[7] back after one clock, F0 as the chip takes it
        self.breaks("changes_too_close", quick, then=["byte_moved", "read_after_clear"])
        self.assertEqual(counts(said(f"{self.folder}/rules.txt")[1])["asks"], 1)

    def test_a_command_that_the_manual_does_not_have(self):
        loaded = talk(host.load(self.program(TELLS)))
        for byte in (0xFF, 0x73, 0x04, 0x11, 0x61):
            self.breaks("command_unknown", RESET + loaded + command(byte))
        for byte in (0xFF, 0x80, 0xF3):
            self.breaks("command_unknown", SLOW_IN + slowly([(True, byte)]))
        # every byte there is, as a command: the table and nothing else gets by. 03 has its own rule
        table = {0x00, 0x01, 0x02, 0x10, 0x60, 0x70, 0x71, 0x72}
        codes = [c for c in range(256) if c != 3]
        fast(self.folder, RESET + idle(1) + [(False, 0, c) for c in codes])
        self.assertEqual({codes[clock - 4] for rule, clock in named(self.folder) if rule == "command_unknown"}, set(codes) - table)
        self.assertEqual({rule for rule, _ in named(self.folder)}, {"command_unknown"})
        codes = [c for c in range(128) if c != 3]
        fast(self.folder, SLOW_IN + slowly([(False, c) for c in codes], hold=4))
        self.assertEqual({codes[(clock - len(SLOW_IN)) // 5] for rule, clock in named(self.folder) if rule == "command_unknown"}, set(codes) - (table - {0x00}))
        self.assertEqual({rule for rule, _ in named(self.folder)}, {"command_unknown"})
        self.keeps(RESET + loaded + [c for g in range(3) for c in command(host.STATUS + g)] + command(host.START) + command(0))
        self.keeps(SLOW_IN + slowly([(False, host.STATUS + g) for g in range(3)] + [(False, host.START)]))

    def test_a_second_word_before_the_first_was_taken(self):
        """I-085, I-103. The lane takes its word some clocks after the start. A second word that arrives before that replaces the first. If the lane
        takes the first word while the three bytes of the second are on their way, both arrive. The watcher names both cases, at the first byte
        of the second word: the first still waited then, so the host cannot have seen room."""
        loaded = talk(host.load(self.program(["sleep 20\ntake A\nhost byte A", "", ""])))
        seen = []
        for wait in range(12, 26):
            clocks = RESET + loaded + talk(host.send(0, 0x11)) + idle(wait) + talk(host.send(0, 0x22)) + idle(30 - wait) + command(host.READ) * 5
            broken, watched, uo = fast(self.folder, clocks)
            self.assertIn(broken, ([], ["no_room"]), watched)
            self.assertEqual(counts(watched)["words"], 2, watched)
            seen.append((bool(broken), told(uo[-5:])))
        replaced, spared, room = (True, [(0, 0, (0x22,))]), (True, [(0, 0, (0x11,))]), (False, [(0, 0, (0x11,))])
        self.assertIn(spared, seen)
        first = seen.index(spared)
        self.assertEqual(seen, [replaced] * first + [spared] * 3 + [room] * (len(seen) - first - 3))           # taken on the clock of the first, second or third byte
        self.assertGreater(first, 0)
        self.assertLess(first + 3, len(seen))
        # A host that asks first and sees room is never named. One that sees no room and sends all the same is named, but for the one case
        # in which the lane takes the word on the very clock of the question: on the next clock there is room (I-103)
        seen = []
        for wait in range(12, 26):
            clocks = RESET + loaded + talk(host.send(0, 0x11)) + idle(wait) + command(host.STATUS) + talk(host.send(0, 0x22))
            broken, watched, uo = fast(self.folder, clocks + idle(8))
            self.assertIn(broken, ([], ["no_room"]), watched)
            seen.append((bool(uo[len(clocks) - 4] & 2), bool(broken)))
        lucky = seen.index((False, False))
        self.assertEqual(seen, [(False, True)] * lucky + [(False, False)] + [(True, False)] * (len(seen) - lucky - 1))
        self.assertGreater(lucky, 0)
        self.assertLess(lucky + 1, len(seen))
        # on the clock after 01 the place is still full, and a word that begins there goes nowhere: the chip does not run. Not a matter of room
        waiting = talk(host.load(self.program(["sleep 60\ntake A"] * 3)) + host.send(0, 1))
        self.keeps(RESET + waiting + command(host.CLEAR) + talk(host.send(0, 3)))
        self.breaks("no_room", RESET + waiting + talk(host.send(0, 3)))
        # I-139, found by Astra: of a first byte the chip looks at six bits, so a word under 40 is a word for group 0 as well. It is
        # named for its room and for its name. Under 41 it is one for group 1, which has room
        for tag, lines in ((0x40, [("no_room", 0x40), ("tag", 0x40)]), (0x41, [("tag", 0x41)]), (0x80, [("no_room", 0x80), ("tag", 0x80)])):
            fast(self.folder, RESET + waiting + talk([(True, tag), (True, 3), (True, 0)]))
            self.assertEqual([(rule, byte) for rule, _, byte in reported(self.folder)], lines)
        # A stop empties the place, so after a new start there is room without asking (I-127): the status says so, and no word is named
        again = RESET + waiting + talk(host.load(self.program(["sleep 60\ntake A"] * 3))) + command(host.STATUS)
        self.assertEqual(self.keeps(again + talk(host.send(0, 3)))[len(again) - 1] & 2, 2)
        # I-099: a slow host is watched in the same way
        slow_load = host.load(self.program(["sleep 60\ntake A"] * 3))
        self.breaks("no_room", SLOW_IN + slowly(slow_load + host.send(0, 1) + host.send(0, 2)))
        self.keeps(SLOW_IN + slowly(slow_load + host.send(0, 1) + host.send(1, 2)))
        # room is a matter of each group: a full place in one says nothing about a word for another, or about a shared register of that number
        for group in range(3):
            other = (group + 1) % 3
            waiting = talk(host.load(self.program(["sleep 60\ntake A"] * 3)) + host.send(group, 1))
            self.keeps(RESET + waiting + talk(host.share(group, 5) + host.send(other, 2)))
            self.breaks("no_room", RESET + waiting + talk(host.share(group, 5) + host.send(other, 2) + host.send(group, 3)))
            self.breaks("no_room", RESET + waiting + talk(host.send(other, 2) + host.send(other, 3)))

    def test_a_record_of_kind_0(self):
        """The assembler cannot write one (I-071), so the word of `host` is changed by hand"""
        data = bytearray(self.program(TELLS))
        words = [k for k in range(len(data) - 8, len(data), 4)]
        at = words[0]
        word = int.from_bytes(data[at:at + 4], "little")
        self.assertNotEqual(word >> 8 & 7, 0)
        data[at:at + 4] = (word & ~(7 << 8)).to_bytes(4, "little")
        self.breaks("kind_zero", RESET + talk(host.load(bytes(data))) + idle(8))
        self.breaks("kind_zero", SLOW_IN + slowly(host.load(bytes(data))) + idle(8))
        # in each group (I-111, found by Astra), and in all three on one clock
        tell = bytes(self.program(TELLS))[at:at + 4]
        for groups in ((0,), (1,), (2,), (0, 1, 2)):
            data = bytearray(self.program(["host byte 1" if g in groups else "" for g in range(3)]))
            places = [k for k in range(len(data) - 3) if data[k:k + 4] == tell]
            self.assertEqual(len(places), len(groups))
            for k in places:
                data[k:k + 4] = (word & ~(7 << 8)).to_bytes(4, "little")
            with self.subTest(groups=groups):
                self.breaks("kind_zero", RESET + talk(host.load(bytes(data))) + idle(8))
                self.assertEqual(counts(said(f"{self.folder}/rules.txt")[1])["records"], len(groups))
                self.assertEqual(len(named(self.folder)), len(groups))                                       # and no line for a group that hands over nothing
        # I-142, found by Astra: one line for each such record. All three groups hand over a record on one clock, and those of any
        # one, two or three of them are of kind 0
        whole = bytes(self.program(["host byte 1"] * 3))
        places = [k for k in range(len(whole) - 3) if whole[k:k + 4] == tell]
        self.assertEqual(len(places), 3)
        for groups in ((0,), (1,), (2,), (0, 1), (0, 2), (1, 2), (0, 1, 2)):
            data = bytearray(whole)
            for g in groups:
                data[places[g]:places[g] + 4] = (word & ~(7 << 8)).to_bytes(4, "little")
            fast(self.folder, RESET + talk(host.load(bytes(data))) + idle(8))
            lines = named(self.folder)
            self.assertEqual(([rule for rule, _ in lines], len({clock for _, clock in lines})), (["kind_zero"] * len(groups), 1), groups)
            self.assertEqual(counts(said(f"{self.folder}/rules.txt")[1])["records"], 3)

    def test_bytes_that_the_manual_does_not_name(self):
        data = self.program(TELLS)
        self.assertEqual(data[:3], bytes([0x20, 0, 1]))
        for at, value, rule in ((0, 0x21, "tag"), (1, 1, "settings"), (2, 0, "settings"), (6, 0x40, "tag"), (6, 0x03, "tag")):
            changed = bytearray(data)
            changed[at] = value
            with self.subTest(at=at):
                self.breaks(rule, RESET + talk(host.load(bytes(changed))))
                self.breaks(rule, SLOW_IN + slowly(host.load(bytes(changed))))
        self.breaks("tag", RESET + talk(host.load(bytes([0x10, 0, 1, 0, 0, 0, 0]) + data)))                     # a section that never ends (I-092)
        # I-125, found by Astra: every byte there is as the first of a section, and as the address and the count of the settings, each in
        # an image of its own after a reset of its own. Only 00, 01, 02 and 20 begin a section, and the settings say 0 and 1
        for before, allowed, rule in (([], {0, 1, 2, 0x20}, "tag"), ([0x20], {0}, "settings"), ([0x20, 0], {1}, "settings")):
            one = lambda byte: RESET + idle(1) + command(0x10) + talk([(True, b) for b in [*before, byte]])
            size = len(one(0))
            fast(self.folder, [clock for byte in range(256) for clock in one(byte)])
            self.assertEqual({(clock // size, clock % size) for _, clock in named(self.folder)}, {(byte, size - 1) for byte in set(range(256)) - allowed}, rule)
            self.assertEqual({name for name, _ in named(self.folder)}, {rule})
        for tag in (0x60, 0xA0, 0xE0):                                                                         # taken for 20, the settings (I-111, found by Astra)
            uo = self.breaks("tag", RESET + talk(host.load(bytes([tag]) + data[1:])) + idle(8) + command(host.READ) * 5)
            self.assertEqual(told(uo[-5:]), [(0, 0, (1,))])
        self.breaks("tag", SLOW_IN + slowly(host.load(bytes([0x60]) + data[1:])))
        loaded = talk(host.load(data))
        for tag, taken in ((0x40, (1, 0)), (0x18, (0, 1)), (0x03, (0, 0)), (0x20, (0, 0))):                    # 40 is taken for 00 and 18 for 10 (I-077)
            _, watched, _ = fast(self.folder, RESET + loaded + talk([(True, tag), (True, 0), (True, 0)]))
            self.assertEqual({rule for rule, _ in named(self.folder)}, {"tag"})
            self.assertEqual((counts(watched)["words"], counts(watched)["shares"]), taken, watched)
        self.keeps(RESET + loaded + talk([(True, 0x17), (True, 0), (True, 0)] + host.send(2, 0)))
        self.breaks("tag", SLOW_IN + slowly(host.load(data) + [(True, 0x18), (True, 0), (True, 0)]))
        self.keeps(SLOW_IN + slowly(host.load(data) + [(True, 0x17), (True, 0), (True, 0)] + host.send(2, 0)))
        # every byte there is, as the first of a message: a word for one of three groups, a shared register, and nothing else
        fast(self.folder, RESET + loaded + talk([(True, b) for tag in range(256) for b in (tag, 0, 0)]))
        first = len(RESET + loaded)
        self.assertEqual({(clock - first) // 3 for rule, clock in named(self.folder) if rule == "tag"}, set(range(256)) - {0, 1, 2} - set(range(0x10, 0x18)))
        self.assertEqual({(clock - first) % 3 for rule, clock in named(self.folder) if rule == "tag"}, {0})

    def test_the_report_names_the_byte(self):
        """Each line ends with the byte that was on ui: for what the chip took on a clock, that byte, and for an instant of a slow host,
        ui when that instant was over. chip/tests/rules_all.py holds the tests that break a rule on purpose to these bytes (I-124)."""
        lines = lambda: reported(self.folder)
        fast(self.folder, RESET + idle(1) + command(0xFF) + command(0x73) + command(0x10) + talk([(True, 0x21)]))
        self.assertEqual(lines(), [("command_unknown", 4, 0xFF), ("command_unknown", 5, 0x73), ("tag", 7, 0x21)])
        fast(self.folder, SLOW_IN + slowly([(False, 0x0F)]))
        self.assertEqual([(rule, byte) for rule, _, byte in lines()], [("command_unknown", 0x8F)])
        # I-139, found by Astra: all eight bits of a data byte. A section under 80 is not one under 00
        for tag in (0x80, 0xC1, 0x7F):
            fast(self.folder, RESET + idle(1) + command(0x10) + talk([(True, tag)]))
            self.assertEqual([(rule, byte) for rule, _, byte in lines()], [("tag", tag)])
        # two changes of ui between two clocks, both too early: each line has its own byte
        apart(self.folder, [(3.5, "reset", 1), (7.5, "ui", 0xF0), (9, "strobe", 1), (12.2, "ui", 0xAA), (12.4, "ui", 0xBB)])
        self.assertEqual([(rule, byte) for rule, _, byte in lines()], [("byte_moved", 0xAA), ("byte_moved", 0xBB)])
        # a byte that comes at the instant of a clock edge, before the edge or after it: the chip takes it on that edge or on the next, and
        # the line shows it either way
        for first, clocks in ((True, [5, 6, 7]), (False, [6, 7])):
            apart(self.folder, [(3.5, "reset", 1), *beside(6.0, "ui", 0xFF, first), (8.5, "ui", 0)], first=0, edges=range(1, 40))
            self.assertEqual(lines(), [("command_unknown", clock, 0xFF) for clock in clocks])

    def test_wires_that_have_their_value_from_the_start(self):
        """A bench may give its inputs their values where it declares them. In this simulator such a value is on the wire before anything
        runs, and no change ever tells a watcher of it. Reset may end at the very instant of a clock edge with no pause between the two,
        and the simulator then runs the watcher's block for the clock before the one that waits for reset. Astra's bench of the third
        review does both, and chip/tests/live_tb.sv does neither: it sets every input with a command, which is a change, and it puts
        a pause around every edge that a test places. Two faults of the watcher showed when Astra's older replays were run against
        the answer to the fifth review:

          - since that answer the watcher kept a copy of ui and uio[7] and filled it at changes only. It took a ui that never changed
            for 00 and such a strobe for low, named a host for way_in_short that kept the manual, and did not name a strobe that was high
            all through reset. Never committed;
          - since its first version it read reset in a block of its own. With reset ending just before an edge it judged that edge with
            reset as it had been, and named way_in_short and strobe_in_reset for a host that kept the manual. Committed, and not found by
            five reviews.

        The watcher now looks at all three wires whenever anything wakes it, and once by itself at the start."""
        for out in (3, 3.5, 4, 5, 6.25):                                        # reset ends at the instant of an edge, and between two
            first = math.ceil(out) - 1                                          # the first clock after reset. In this bench an edge at the instant of the end comes after it
            self.assertEqual(still(self.folder, 0x03, 0, out), [], out)         # a slow host that then does nothing
            self.assertEqual(still(self.folder, 0x00, 0, out), [], out)         # and a fast one
            self.assertEqual(still(self.folder, 0x03, 1, out), [("strobe_in_reset", first, 0x03)], out)
        # the line about a reset shows the byte that is on the wires, also when it never changed
        self.assertEqual(still(self.folder, 0x03, 0, 2.5), [("reset_short", 2, 0x03)])
        self.assertEqual(still(self.folder, 0x03, 0, 2), [("reset_short", 2, 0x03)])
        self.assertEqual(still(self.folder, 0xA5, 0, 2.5)[0], ("reset_short", 2, 0xA5))
        # A board that starts with reset off, again with nothing that changes. The manual wants the reset before anything else, so the
        # start counts as a reset of no length: one line, as soon as two edges have told the period. The reset that follows is
        # measured from its own beginning
        start = ("reset_short", 2, 0x03)
        self.assertEqual(still(self.folder, 0x03, 0, 4.5, since=1.25), [start])
        self.assertEqual(still(self.folder, 0x03, 0, 5, since=2), [start])
        self.assertEqual(still(self.folder, 0x03, 0, 4.5, since=2.25), [start, ("reset_short", 4, 0x03)])
        self.assertEqual(still(self.folder, 0x03, 0, 5, since=3), [start, ("reset_short", 5, 0x03)])
        self.assertEqual(still(self.folder, 0x03, 1, 4.5, since=1.25), [start, ("strobe_in_reset", 4, 0x03)])

    def test_a_change_in_the_last_instant_of_a_run(self):
        """I-150, found by Astra: a bench that changes ui and finishes at that very instant. The watcher judged the last instant without
        looking at the wires once more, so the change was lost. With a pause or a ps before the end it was named"""
        moves = "#4100000 ui=8'hF0; #1000000 pin=1; #1000000 ui=8'h55; "                   # 55 one clock after the strobe that sent F0
        for tail in ("$finish;", "#0; $finish;", "#1; $finish;"):
            self.assertEqual(still(self.folder, 0x03, 0, 3.5, then=moves + tail), [("byte_moved", 9, 0x55)], tail)
        self.assertEqual(still(self.folder, 0x03, 0, 3.5, then=moves.replace("ui=8'h55; ", "") + "$finish;"), [])

    def test_a_change_that_is_undone_before_anything_can_look(self):
        """A bench can write a wire twice with no time and no pause between, and nothing, the chip least of all, can see the value in
        the middle. Whether the simulator still tells of a change depends on how the wire is connected: for ui of the bench above it
        does, for uio[7] and for reset it does not. The watcher read ui in a block that this woke, so it named byte_moved for such a
        ui and nothing for such a strobe. It now compares what it sees with what it saw last, on all three wires alike: a value that
        nothing could see is no change. With a pause between the two writes the value is there for others to see, and then it is a
        change as before."""
        byte = "#5750000 ui = 8'h81; #500000 pin = 1; #{} "                                 # reset ends at 3.5. A slow host puts 81 there at 9.25 and sends it at 9.75
        for after, clock in ((1000000, 10), (1250000, 11)):                                 # 1 clock later, between two edges, and at the instant of the edge at 11
            self.assertEqual(still(self.folder, 0x03, 0, 3.5, then=byte.format(after) + "ui = 8'h55; ui = 8'h81;"), [], after)
            self.assertEqual(still(self.folder, 0x03, 0, 3.5, then=byte.format(after) + "ui = 8'h55; #0 ui = 8'h81;"), [("byte_moved", clock, 0x81)], after)
            self.assertEqual(still(self.folder, 0x03, 0, 3.5, then=byte.format(after) + "ui = 8'h55;"), [("byte_moved", clock, 0x55)], after)
        twice = "#5750000 pin = 1; {} pin = 0; #2000000 ui = 8'h81; #500000 pin = 1;"       # the strobe up and down at 9.25, a byte 2 clocks later and its strobe
        self.assertEqual(still(self.folder, 0x03, 0, 3.5, then=twice.format("")), [])
        self.assertEqual(still(self.folder, 0x03, 0, 3.5, then=twice.format("#0")), [("byte_moved", 11, 0x81), ("changes_too_close", 11, 0x81)])
        again = "#1750000 rst_n = 0; {} rst_n = 1;"                                         # reset on again at 5.25, and off
        self.assertEqual(still(self.folder, 0x00, 0, 3.5, then=again.format("")), [])
        self.assertEqual(still(self.folder, 0x00, 0, 3.5, then=again.format("#0")), [("reset_short", 5, 0x00)])

    def test_a_report_that_is_not_whole_is_refused(self):
        """I-158, found by Astra: with its summary cut off, a report with one line looked clean to the three readers of this file"""
        apart(self.folder, [(3.5, "reset", 1), (4.1, "ui", 0xF0)])
        path = Path(self.folder, "rules.txt")
        self.assertEqual(reported(self.folder), [("way_in_short", 4, 0xF0)])
        text = path.read_text().splitlines()
        rule, last = text
        without = [re.sub(rf"\d+ {name}, ", "", last) for name in ("bytes", "records", "words", "shares", "reads", "asks")]
        # I-184, found by Astra: and a summary with its middle gone, or with other words there, passed
        spoilt = [[rule, other] for other in (*without, "watched 8 clocks, 1 broken", "watched 8 clocks, garbage, 1 broken", last + " ", last.replace(", ", " "))]
        self.assertTrue(all(other != last for _, other in spoilt))
        path.write_text(rule[:-2] + "xx\n" + last + "\n")                                  # I-196, found by Astra: a byte that nobody set is still a line
        self.assertEqual(reported(self.folder), [("way_in_short", 4, "xx")])
        for cut in ([rule], [last], [], [rule, rule, last], [last.replace("1 broken", "2 broken")], ["way_in_short 4", last], ["", last], *spoilt):
            path.write_text("".join(line + "\n" for line in cut))
            for read in (reported, named, lambda folder: said(Path(folder, "rules.txt"))):
                self.assertRaises(ValueError, read, self.folder)

    def test_the_bench_makes_every_edge_that_a_test_asks_for(self):
        """I-134, found by Astra: ten edges are ten clocks, however close they are"""
        for ps in (1_000, 200_000, 250_000, 250_001, 3_000_000):
            period = ps / MHZ
            broken, watched = apart(self.folder, [(3.1 * period, "reset", 1)], first=0, edges=[k * period for k in range(1, 11)], end=11 * period)
            self.assertEqual((broken, counts(watched)["clocks"]), ([], 10), ps)
        self.assertRaises(ValueError, apart, self.folder, [], edges=[1, 1.000001])
        # I-151, found by Astra: edges given as an iterator are all made, and an edge asked for twice is refused, not made once
        broken, watched = apart(self.folder, [(3.5, "reset", 1)], first=0, edges=iter(range(1, 11)), end=11)
        self.assertEqual((broken, counts(watched)["clocks"]), ([], 10))
        self.assertRaises(ValueError, apart, self.folder, [(3.5, "reset", 1)], first=0, edges=[1, 2, *range(2, 11)], end=11)
        self.assertRaises(ValueError, apart, self.folder, [(3.5, "reset", 1)], first=0, edges=[1, 2, 2.0000001, 3], end=11)
        # I-183, found by Astra: an edge at the end of the run is made whether or not a change places it, and nothing comes after the end
        for moves in ([(4, "reset", 1)], beside(4, "reset", 1, False), beside(4, "reset", 1, True)):
            self.assertEqual(counts(apart(self.folder, moves, edges=range(1, 6), first=0, end=4)[1])["clocks"], 4, moves)
        for late in ([(4.1, "reset", 1)], beside(5, "reset", 1, True)):
            self.assertRaises(ValueError, apart, self.folder, late, edges=range(1, 6), first=0, end=4)
        # I-195, found by Astra: without `edges`, the last edge is the one before the end, whatever is at the end
        self.assertEqual(counts(apart(self.folder, [(3.5, "reset", 1)], first=0, end=4)[1])["clocks"], 3)
        for last in ("nothing", "ui"):
            self.assertRaises(ValueError, apart, self.folder, [(3.5, "reset", 1), (4, last, 0)], first=0, end=4)

    def test_times_long_after_the_start(self):
        """I-139, found by Astra: no test ran for longer than 4.3 ms, which is where a time that is kept in 32 bits starts again from 0.
        A watcher that kept the beginning of a reset or the last change of uio[7] that way passed them all. Here the same limits, kept
        and missed, 5 ms after the start."""
        again = [(3.5, "reset", 1), (5000.2, "reset", 0)]
        self.assertEqual(apart(self.folder, again + [(5001.2, "reset", 1)], first=0, end=5008)[0], ["reset_short"])
        self.assertEqual(apart(self.folder, again + [(5003.1, "reset", 1)], first=0, end=5008)[0], ["reset_short"])
        self.assertEqual(apart(self.folder, again + [(5003.2, "reset", 1)], first=0, end=5008)[0], [])
        ask = [(3.5, "reset", 1), (7.6, "ui", 0xF0), (5000.3, "strobe", 1)]
        self.assertEqual(apart(self.folder, ask + [(5005.2, "strobe", 0)], end=5012)[0], ["changes_too_close"])
        self.assertEqual(apart(self.folder, ask + [(5005.3, "strobe", 0)], end=5012)[0], [])
        self.assertEqual(apart(self.folder, ask + [(5004.2, "ui", 0xE0)], end=5012)[0], ["byte_moved"])
        broken, watched = apart(self.folder, ask + [(5004.3, "ui", 0xE0)], end=5012)
        self.assertEqual((broken, counts(watched)["asks"], counts(watched)["clocks"]), ([], 1, 5011))
        # I-155, found by Astra: the way in, 5 ms after the start. A watcher that kept the last change of ui in 32 bits passed every test.
        # Each time that the watcher keeps is tried here once past its limit and once inside it
        self.assertEqual(apart(self.folder, [(4999.5, "ui", 3), (5000.2, "reset", 1)], first=0, end=5008)[0], ["way_in_short"])
        self.assertEqual(apart(self.folder, [(4998.2, "ui", 3), (5000.2, "reset", 1)], first=0, end=5008)[0], [])
        self.assertEqual(apart(self.folder, [(0.5, "strobe", 1), (4999.5, "strobe", 0), (5000.2, "reset", 1)], end=5008)[0], ["strobe_in_reset"])
        self.assertEqual(apart(self.folder, [(0.5, "strobe", 1), (4998.2, "strobe", 0), (5000.2, "reset", 1)], end=5008)[0], [])
        self.assertEqual(apart(self.folder, [(5000.2, "reset", 1), (5003.1, "ui", 0xF0)], end=5008)[0], ["way_in_short"])
        self.assertEqual(apart(self.folder, [(5000.2, "reset", 1), (5004.3, "ui", 0xF0)], end=5008)[0], [])
        self.assertEqual(apart(self.folder, [(5000.2, "reset", 1), (5003.1, "strobe", 1)], end=5008)[0], ["strobe_at_entry"])
        self.assertEqual(apart(self.folder, [(4990.5, "clock", 2), (4999.5, "reset", 1)], first=0, end=5008)[0], ["clock_changed"])
        apart(self.folder, [(4999.7, "ui", 0x90), (5000.5, "reset", 1), (5000.7, "ui", 0)], first=0, end=5008)
        self.assertEqual(reported(self.folder), [("first_clock", 5000, 0x90)])
        # I-192, found by Astra: a clock whose period is 5 ms. It keeps its speed, and reset lasts longer than three periods
        self.assertEqual(apart(self.folder, [(15500, "reset", 1)], first=0, edges=range(5000, 40001, 5000), end=40001)[0], [])
        # I-181, found by Astra: a reset of 5 ms that ends before two edges have told the period, so its length waits for the verdict
        for end in (4295, 5000):
            self.assertEqual(apart(self.folder, [(end, "reset", 1)], first=0, edges=range(end - 1, end + 12), end=end + 11)[0], [], end)

    def test_a_slow_host_one_step_past_each_limit(self):
        """ui stays for 4 clocks after the change, and the next change comes after 5: kept, and missed by one clock"""
        start = slowly(host.load(self.program(TELLS))[:2], hold=4)
        byte = lambda hold, value=0x20: [(False, 0, value), *[(False, 1, value)] * hold]
        self.keeps(SLOW_IN + start + byte(4) + [(False, 1, 0)] + [(False, 0, 0)] * 6)
        self.breaks("byte_moved", SLOW_IN + start + byte(3) + [(False, 1, 0)] * 2 + [(False, 0, 0)] * 6)        # ui after 3 clocks, the change after 5
        self.breaks("byte_moved", SLOW_IN + start + byte(1) + [(False, 1, 0)] * 6)
        self.breaks("byte_moved", SLOW_IN + start + start[-1:] + [(False, 1, 0x20)] * 6)                         # the byte and the change at one instant
        self.breaks("changes_too_close", SLOW_IN + start + byte(4) + [(False, 0, 0x20)] * 6, then=["settings"])  # the change after 4 clocks. 20 counts twice
        self.breaks("changes_too_close", SLOW_IN + start + byte(3) + [(False, 0, 0x20)] * 6, then=["settings"])

    def test_a_slow_host_with_a_clock_of_its_own(self):
        """The limits again, for changes that fall anywhere between the chip's clocks: one picosecond inside and one outside. The chip's clock
        rises at every whole number. I-087: ui that comes after the change, and two changes between two clocks. I-094: at exactly the limit the
        verdict is the same whichever of two things at one instant the simulator takes first."""
        ps = 1 / MHZ
        ask = lambda t: [(t, "ui", 0xF0), (t + 1.3, "strobe", 1)]
        self.assertEqual(apart(self.folder, [(3.5, "reset", 1), *ask(7.5)])[0], [])
        self.assertEqual(apart(self.folder, [(1.5, "ui", 3), (3.5, "reset", 1), *ask(7.5)], first=0)[0], [])
        self.assertEqual(apart(self.folder, [(1.5 + ps, "ui", 3), (3.5, "reset", 1), *ask(7.5)], first=0)[0], ["way_in_short"])
        self.assertEqual(apart(self.folder, [(3.5, "reset", 1), *ask(7.5 - ps)])[0], ["way_in_short"])
        self.assertEqual(apart(self.folder, [(0.2, "strobe", 1), (1.5, "strobe", 0), (3.5, "reset", 1), *ask(7.5)])[0], [])
        self.assertEqual(apart(self.folder, [(0.2, "strobe", 1), (1.5 + ps, "strobe", 0), (3.5, "reset", 1), *ask(7.5)])[0], ["strobe_in_reset"])
        self.assertEqual(apart(self.folder, [(3.5, "reset", 1), (7.5, "strobe", 1)])[0], [])                    # 03 as data
        self.assertEqual(apart(self.folder, [(3.5, "reset", 1), (7.5 - ps, "strobe", 1)])[0], ["strobe_at_entry"])
        self.assertEqual(apart(self.folder, [(3.5, "reset", 1), (3.7, "strobe", 1), (3.8, "strobe", 0), *ask(7.5)])[0], ["strobe_at_entry"])   # a pulse no clock sees
        two = lambda held, gap: [(3.5, "reset", 1), (7.5, "ui", 0xF0), (8.8, "strobe", 1), (8.8 + held, "ui", 0xE0), (8.8 + gap, "strobe", 0)]
        self.assertEqual(apart(self.folder, two(4, 5)), ([], "watched 39 clocks, 2 bytes, 0 records, 0 words, 0 shares, 1 reads, 1 asks, 0 broken"))
        self.assertEqual(apart(self.folder, two(4 - ps, 5))[0], ["byte_moved"])
        self.assertEqual(apart(self.folder, two(4, 5 - ps))[0], ["changes_too_close"])
        self.assertEqual(apart(self.folder, [(3.5, "reset", 1), (8.5, "strobe", 1), (8.6, "ui", 0xF0), (9.6, "strobe", 0), (9.7, "strobe", 1)])[0], ["byte_moved", "changes_too_close"])
        # the changes on the chip's rising edges, at exactly the limits, each before its edge or after it in every combination. The test makes
        # the clock, because one that runs by itself comes before every change of its instant in this bench
        for sides in itertools.product((True, False), repeat=3):
            changes = [(3.5, "reset", 1), (7.5, "ui", 0xF0), *beside(9, "strobe", 1, sides[0]), *beside(13, "ui", 0xE0, sides[1]), *beside(14, "strobe", 0, sides[2])]
            self.assertEqual(apart(self.folder, changes, edges=range(1, 40)), ([], "watched 39 clocks, 2 bytes, 0 records, 0 words, 0 shares, 1 reads, 1 asks, 0 broken"), sides)
            late = [(3.5, "reset", 1), (7.5, "ui", 0xF0), *beside(9, "strobe", 1, sides[0]), (12.999999, "ui", 0xE0), *beside(14, "strobe", 0, sides[2])]
            self.assertEqual(apart(self.folder, late, edges=range(1, 40))[0], ["byte_moved"], sides)
        self.assertEqual(apart(self.folder, [(3.5, "reset", 1), (7.5, "ui", 0xF0), (9, "strobe", 1), (13, "ui", 0xE0), (14, "strobe", 0)]),
                         ([], "watched 39 clocks, 2 bytes, 0 records, 0 words, 0 shares, 1 reads, 1 asks, 0 broken"))

    def test_changes_at_one_instant_in_any_order(self):
        """I-098. A host may reset in the middle of a byte. If it moves ui and uio[7] at the instant at which it begins the reset, reset goes
        first, in whatever order a simulator is told about the three. Without the reset the same two changes break two rules, in any order."""
        byte = [(3.5, "reset", 1), (7.6, "ui", 0xF0), (8.2, "strobe", 1)]
        same = [(10.5, "reset", 0), (10.5, "ui", 3), (10.5, "strobe", 0)]
        seen = set()
        for order in itertools.permutations(same):
            for pause in range(4):
                changes = list(order)
                if pause:
                    changes.insert(pause, (10.5, "nothing", 0))
                broken, watched = apart(self.folder, byte + changes + [(14.5, "reset", 1)])
                self.assertEqual(broken, [], (order, pause))
                seen.add(watched)
        self.assertEqual(len(seen), 1, seen)
        seen = set()
        for order in itertools.permutations(same[1:]):
            for pause in range(2):
                changes = list(order)
                if pause:
                    changes.insert(1, (10.5, "nothing", 0))
                seen.add(str(apart(self.folder, byte + changes)))
        self.assertEqual(seen, {str((["byte_moved", "changes_too_close"], "watched 39 clocks, 2 bytes, 0 records, 0 words, 0 shares, 0 reads, 0 asks, 3 broken"))})
        # a rule that was broken before the reset began stays broken, also when no clock edge lies between the two
        self.assertEqual(apart(self.folder, byte + [(9.3, "strobe", 0), (9.4, "reset", 0), (11, "ui", 0), (14.5, "reset", 1)])[0], ["changes_too_close"])
        # the last thing that a host does is judged too, though no clock edge follows it. It is written with the clock that it belongs to
        self.assertEqual(apart(self.folder, byte + [(9.3, "strobe", 0)], end=9.6)[0], ["changes_too_close"])
        self.assertEqual(named(self.folder), [("changes_too_close", 9)])
        apart(self.folder, byte + [(9.3, "strobe", 0)])
        self.assertEqual(named(self.folder), [("changes_too_close", 9)])
        # a change of uio[7] in reset counts for the distance to the next one: here 4.8 clocks, with the way in broken before that
        self.assertEqual(apart(self.folder, [(2.6, "strobe", 1), (3.0, "strobe", 0), (3.5, "reset", 1), (7.6, "ui", 0xF0), (7.8, "strobe", 1)])[0], ["strobe_in_reset", "changes_too_close"])
        self.assertEqual(apart(self.folder, [(2.6, "strobe", 1), (3.0, "strobe", 0), (3.5, "reset", 1), (7.6, "ui", 0xF0), (8.0, "strobe", 1)])[0], ["strobe_in_reset"])

    def test_a_wire_that_moves_at_the_instant_at_which_reset_ends(self):
        """I-148, found by Astra: reset ends at the instant of a clock edge, and at the same instant ui becomes 03 or uio[7] rises. The move
        belongs to the end of reset in every order of the three, so it is one line about the end of reset. The watcher judged the way in
        at the edge, before the instant was over, and then counted the same move again as one after reset: two lines in one order, the
        wrong rule in another. When the edge comes before the end of reset, the first clock is the next edge, and the line is its"""
        for signal, start, value, rule in (("ui", 0x00, 0x03, "way_in_short"), ("strobe", 0x03, 1, "strobe_in_reset")):
            for order, pause in itertools.product(("wre", "wer", "rew", "erw", "rwe", "ewr"), (False, True)):
                actions = dict(w=(signal, value), r=("reset", 1), e=("edge", 0))
                events = [(4, *event) for c in order for event in ([actions[c], ("nothing", 0)] if pause else [actions[c]])]
                apart(self.folder, events, first=start, edges=range(1, 15), end=15)
                lines = reported(self.folder)
                if signal == "ui" and order.index("e") < order.index("w"):
                    # the first clock after reset found no 03 on ui: the host asked for no way in there, and its 03 a clock later is a command
                    self.assertEqual([line[0] for line in lines], ["slow_way_in" if order.index("r") < order.index("e") else "way_in_short"], (order, pause))
                    continue
                self.assertEqual(lines, [(rule, 3 if order.index("r") < order.index("e") else 4, 0x03)], (signal, order, pause))
        # I-181, found by Astra: the same 300 clocks after the start, for the number of the clock in a line that waits for its instant
        apart(self.folder, [(300, "ui", 3), *beside(300, "reset", 1, True)], first=0, edges=range(1, 309), end=310)
        self.assertEqual(reported(self.folder), [("way_in_short", 299, 0x03)])

    def test_changes_before_the_first_clock_are_told_like_those_after_it(self):
        """I-149, found by Astra: reset ends at 3.5, and before the first clock at 4 ui goes to 55, uio[7] rises, ui goes back to 03 and uio[7]
        falls. The watcher counted those changes and told them at the first clock with its byte, ui first. Half a clock later the same
        changes came out in order, each with its own byte. Now both are the same, also with two more changes of ui"""
        want = [("way_in_short", 0x55), ("strobe_at_entry", 0x55), ("way_in_short", 0x03), ("strobe_at_entry", 0x03)]
        for at in (3.6, 4.1):
            moves = [(3.5, "reset", 1), (at, "ui", 0x55), (at + .05, "strobe", 1), (at + .1, "ui", 3), (at + .2, "strobe", 0)]
            apart(self.folder, moves)
            self.assertEqual([(rule, byte) for rule, _, byte in reported(self.folder)], want, at)
            apart(self.folder, moves + [(at + .25, "ui", 0x66), (at + .28, "ui", 0x03)])
            self.assertEqual([(rule, byte) for rule, _, byte in reported(self.folder)], want + [("way_in_short", 0x66), ("way_in_short", 0x03)], at)
            # I-181, found by Astra: with a byte whose top bit is set, and one that is 03 but for that bit
            for byte in (0xE5, 0x83):
                apart(self.folder, [(3.5, "reset", 1), (at, "ui", byte), (at + .1, "ui", 3)])
                self.assertEqual([(rule, shown) for rule, _, shown in reported(self.folder)], [("way_in_short", byte), ("way_in_short", 0x03)], at)
        # 83 on ui when reset ends, and 03 in time for the first clock: a line for what was there, and one for the change
        apart(self.folder, [(3.5, "reset", 1), (3.7, "ui", 3)], first=0x83)
        self.assertEqual(reported(self.folder), [("way_in_short", 3, 0x03)] * 2)

    def test_changes_are_kept_only_until_the_first_clock(self):
        """I-182, found by Astra: the changes after the end of a reset are kept for the first clock after it, which tells them. The watcher
        kept every later change too, for as long as the host talked, and nobody ever read them"""
        peek = Path(self.folder, "peek.sv")
        peek.write_text('module peek; final $display("KEPT %0d", host_rules.early.size()); endmodule\n')
        exe = Path(self.folder, "peek.vvp")
        subprocess.run([TOOLS / "iverilog", "-g2012", "-s", "live_tb", "-s", "host_rules", "-s", "peek", "-o", exe, *map(str, [peek, fake_board.BENCH, RULES, *RTL, MEMORY])], check=True)
        kept, run = [], subprocess.run

        def listen(*args, **how):
            done = run(*args, **how)
            kept.extend(int(line.split()[1]) for line in done.stdout.splitlines() if line.startswith("KEPT"))
            return done

        with mock.patch.object(sys.modules[__name__], "build", lambda: exe), mock.patch.object(subprocess, "run", listen):
            for n in (4, 256):
                self.assertEqual(fast(self.folder, RESET + idle(1) + (command(host.CLEAR) + idle(1)) * n)[0], [])
            apart(self.folder, [(3.5, "reset", 1), (3.6, "ui", 0x55), (3.7, "ui", 3), (9, "ui", 0xF0), (9.5, "strobe", 1)])
        self.assertEqual(kept, [0, 0, 2])

    def test_three_records_on_one_clock_are_all_counted(self):
        """I-088"""
        broken, watched, uo = fast(self.folder, RESET + talk(host.load(self.program(["host byte 1"] * 3))) + idle(4) + command(host.READ) * 16)
        self.assertEqual(broken, [], watched)
        self.assertEqual(sorted(told(uo[-16:])), [(0, 0, (1,)), (1, 0, (1,)), (2, 0, (1,))])
        self.assertEqual(counts(watched)["records"], 3, watched)


class Counted(unittest.TestCase):
    """What chip/tests/rules_all.py counts when the chip's own tests run with the watcher: which runs are watched, and what a test that
    breaks a rule on purpose may break."""

    def test_the_chips_own_verilog_is_watched_under_any_name_and_a_changed_chip_is_not(self):
        """I-122 and I-123, found by Astra. Whether a bench gets the watcher is decided by the bytes of its Verilog, where it is built: not by
        the names of the files, and not by the test that runs it. A test had said of an unchanged copy that it was a changed chip, and the
        chip's own files, named in CHIP_RTL, had counted as other Verilog."""
        wild, top = ROOT / "chip/tests/wild_tb.sv", Path(RTL[0]).read_text()
        old = "clock <= run ? clock + 1'b1 : 16'd0;"
        self.assertEqual(top.count(old), 1)
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as notes:
            copy = [Path(d, f"copy{n}.sv") for n in range(2)]
            for path, source in zip(copy, RTL):
                path.write_bytes(Path(source).read_bytes())
            changed = [Path(d, "changed.sv"), copy[1]]
            changed[0].write_text(top.replace(old, "clock <= run ? clock + 2'd2 : 16'd0;"))
            left = lambda: sorted(path.suffix for path in Path(notes).iterdir())
            with mock.patch.object(cosim, "WATCH", notes):
                self.assertTrue(cosim.own(RTL) and cosim.own(copy) and cosim.own([str(path) for path in RTL]))
                self.assertTrue(cosim.own(copy[::-1]))                              # I-135, found by Astra: the order of the files means nothing to the compiler
                self.assertFalse(cosim.own(changed) or cosim.own(copy[:1]) or cosim.own(copy + copy[:1]) or cosim.own([copy[0], copy[0]]))
                for n, rtl in enumerate((RTL, copy, [str(path) for path in RTL])):
                    exe = cosim.bench(Path(d, f"own{n}.vvp"), "wild_tb", wild, rtl)
                    self.assertIn(cosim.where(exe), cosim.WATCHED)
                    option, report = cosim.note(exe)
                    self.assertEqual((option, report.suffix, left()), ([f"+rules={report}"], ".txt", [".asked"] * (n + 1)))
                    self.assertIn(cosim.where(cosim.build(rtl=rtl)), cosim.WATCHED)
                other = cosim.bench(Path(d, "other.vvp"), "wild_tb", wild, changed)
                self.assertEqual((cosim.where(other) in cosim.WATCHED, cosim.ASIDE[cosim.where(other)], cosim.note(other)), (False, cosim.CHANGED, ([], None)))
                self.assertEqual([path.read_text() for path in Path(notes).glob("*.unwatched")], [cosim.CHANGED])
                self.assertEqual(cosim.ASIDE[cosim.where(cosim.build(rtl=changed))], cosim.CHANGED)
                self.assertEqual(cosim.ASIDE[cosim.where(cosim.build(groups=6))], "a chip of 6 groups, and the watcher is written for three")
                # I-193, found by Astra: the stock chip is built in the place where the cache has the changed one, and then the changed one is asked
                # for again. The cache gives a bench of the changed chip, and nobody vouches for the one in the old place
                # In a cache of its own, since other tests may run beside this one and use the common one
                with mock.patch.object(cosim, "ROOT", Path(d, "private")):
                    cached = cosim.build(rtl=changed)
                    self.assertEqual(cosim.build(rtl=changed), cached)
                    with mock.patch.object(cosim, "WATCH", None):
                        cosim.bench(cached, "bench", cosim.BENCH)
                    self.assertRaises(RuntimeError, cosim.note, cached)
                    again = cosim.build(rtl=changed)
                    self.assertNotEqual(again, cached)
                    self.assertEqual(cosim.ASIDE[cosim.where(again)], cosim.CHANGED)
                    self.assertRaises(RuntimeError, cosim.note, cached)
                # a bench that chip/cosim.py did not build has nobody to say what it is (I-113)
                plain = Path(d, "plain.vvp")
                subprocess.run([TOOLS / "iverilog", "-g2012", "-s", "wild_tb", "-o", plain, wild, *map(str, RTL), MEMORY], check=True)
                self.assertRaises(RuntimeError, cosim.note, plain)
                self.assertEqual(left(), [".asked"] * 3 + [".unwatched"])
                # I-136, found by Astra: one file under three spellings is one bench. The changed chip at `other` is set aside under each, and
                # once the stock chip is built there without the watcher, nobody can vouch for it under any of them
                spellings = (other, str(other), Path(os.path.relpath(other)))
                self.assertEqual([cosim.note(s) for s in spellings], [([], None)] * 3)
                with mock.patch.object(cosim, "WATCH", None):
                    cosim.bench(str(other), "wild_tb", wild)
                for s in spellings:
                    self.assertRaises(RuntimeError, cosim.note, s)
                # I-180, found by Astra: nor under another name of the same file, which is a hard link everywhere, and on this Mac also the name
                # in capitals. And a bench that was built anew without chip/cosim.py is not the one that was put down either
                for n, again in enumerate(("hard", "capitals", "behind")):
                    exe = cosim.bench(Path(d, f"twice{n}.vvp"), "wild_tb", wild, changed)
                    link = {"hard": Path(d, f"link{n}.vvp"), "capitals": Path(d, f"TWICE{n}.VVP"), "behind": exe}[again]
                    if again == "hard":
                        os.link(exe, link)
                    if not link.exists():
                        continue                                                    # a disk on which the name in capitals is another file
                    self.assertTrue(link.samefile(exe))
                    self.assertEqual((cosim.note(exe), cosim.note(link)), (([], None), ([], None)), again)
                    before = exe.read_bytes()
                    if again == "behind":
                        subprocess.run([TOOLS / "iverilog", "-g2012", "-s", "wild_tb", "-o", exe, wild, *map(str, RTL), MEMORY], check=True)
                    else:
                        with mock.patch.object(cosim, "WATCH", None):
                            cosim.bench(link, "wild_tb", wild)
                    self.assertNotEqual(link.read_bytes(), before)
                    self.assertRaises(RuntimeError, cosim.note, link)
                    if exe.read_bytes() != before:                                  # the compiler wrote into the file that has both names
                        self.assertRaises(RuntimeError, cosim.note, exe)
            with mock.patch.object(cosim, "WATCH", None):                                         # and with no folder for the reports nothing is watched or noted
                quiet = cosim.bench(Path(d, "quiet.vvp"), "wild_tb", wild)
                self.assertEqual((cosim.where(quiet) in cosim.WATCHED, cosim.where(quiet) in cosim.ASIDE, cosim.note(quiet), cosim.note(plain)), (False, False, ([], None), ([], None)))

    def test_a_test_may_break_only_what_is_listed_run_by_run(self):
        """I-124, found by Astra. The list used to name the rules that a test may break, for all of its runs together. Other wrong bytes in
        other runs of the same test then passed for the ones that were meant."""
        from chip.tests.rules_all import differs, each, kind
        self.assertEqual(kind([]), "nothing")
        self.assertEqual(kind(["tag 7 03", "command_unknown 9 90", "command_unknown 12 82", "command_unknown 40 90"]), "command_unknown 82 90x2; tag 03")
        self.assertEqual("; ".join([each("command_unknown", {0x90, 0x82}), each("tag", {3}, 2)]), kind(["tag 1 03", "command_unknown 2 90", "tag 3 03", "command_unknown 4 82"]))
        listed = {"nothing": 2, "command_unknown 90": 1, "command_unknown 82": 1}
        good = ["nothing", "command_unknown 90", "command_unknown 82", "nothing"]
        self.assertIsNone(differs(good, listed))
        self.assertIsNone(differs(good[::-1], listed))                                           # the order of the runs does not count
        for runs in (["nothing", "command_unknown ff", "command_unknown ff", "nothing"],         # Astra's: the same rule as often, with other bytes
                     ["command_unknown ff", "command_unknown 90", "command_unknown 82", "command_unknown ff"],
                     ["command_unknown 90", "command_unknown 90", "nothing", "nothing"],         # one of the two bytes twice
                     ["nothing"] * 4,                                                            # what was meant is gone
                     ["nothing", "command_unknown 82 90", "nothing", "nothing"],                 # both in one run
                     ["nothing", "command_unknown 90x2", "command_unknown 82", "nothing"],       # one of them twice in its run
                     ["nothing", "command_unknown 90; tag 03", "command_unknown 82", "nothing"], # another rule beside it
                     good + ["nothing"], good[:3], good[1:], []):                                # a run more, a run fewer
            self.assertTrue(differs(runs, listed), runs)
        self.assertIsNone(differs(["nothing"] * 5, None))                                        # a test that is not listed breaks nothing
        self.assertTrue(differs(["nothing", "tag 03"], None))
        self.assertTrue(differs([], {"nothing": 1}))

    def test_a_test_may_break_a_rule_only_where_and_when_it_is_listed(self):
        """I-124 again, found by Astra in the fifth review. The same wrong bytes, as often, sent in other runs of the test or later in their
        own runs, where the test no longer looks at what they do: the list was kept, the test passed, and it had stopped noticing a chip that
        starts on 82. The run and the clock of every line are held by chip/tests/rules_on_purpose.txt."""
        from chip.tests.rules_all import ON_PURPOSE, PLACED, differs, kind, misplaced, placed, runs_of
        runs = [(7, 0, []), (7, 1, []), (7, 2, ["command_unknown 2 90"]), (7, 3, ["command_unknown 22 82"])]
        saved = placed("t.x", [lines for _, _, lines in runs])
        self.assertEqual(saved, ["t.x 4 runs", "t.x run 2: command_unknown 2 90", "t.x run 3: command_unknown 22 82"])
        self.assertEqual(runs_of("t.x", saved), [lines for _, _, lines in runs])
        self.assertIsNone(misplaced("t.x", runs, ["# a comment", "t.w 1 runs", *saved, "t.y 1 runs", "t.y run 0: tag 3 03"]))
        self.assertIsNone(misplaced("t.x", [(7, n + 40, lines) for _, n, lines in runs][::-1], saved))         # the runs are numbered within the process, from anywhere, and come in any order
        self.assertIsNone(misplaced("t.x", [(7, 9, []), (7, 10, []), (7, 100, runs[2][2]), (7, 101, runs[3][2])], saved))   # by number, not as text
        moved = [(7, 0, ["command_unknown 23 90"]), (7, 1, ["command_unknown 35 82"]), (7, 2, []), (7, 3, [])]  # Astra's: in the two other runs
        late = [(7, 0, []), (7, 1, []), (7, 2, ["command_unknown 23 90"]), (7, 3, ["command_unknown 23 82"])]   # Astra's: in their own runs, after the test has looked
        swapped = [(7, 0, []), (7, 1, []), (7, 2, runs[3][2]), (7, 3, runs[2][2])]
        apart = [(7, 0, []), (7, 1, []), (8, 0, runs[2][2]), (8, 1, runs[3][2])]                               # from two processes, so in no order
        for other in (moved, late, swapped, apart, runs[:3], runs + [(7, 4, [])], [(7, 0, [])] + [(7, n + 1, lines) for _, n, lines in runs]):
            self.assertIsNone(differs([kind(lines) for _, _, lines in other], dict(Counter(kind(lines) for _, _, lines in runs))) if len(other) == 4 else None)
            self.assertTrue(misplaced("t.x", other, saved), other)
        self.assertTrue(misplaced("t.x", runs, []))
        self.assertTrue(misplaced("t.x", runs, ["t.y 4 runs"]))
        # The file as it is fits the list: it has the tests of the list and no others, and each run in it breaks what the list says
        saved = PLACED.read_text().splitlines()
        self.assertEqual({line.split()[0] for line in saved if not line.startswith("#")}, set(ON_PURPOSE))
        for test, (_, expected) in ON_PURPOSE.items():
            self.assertIsNone(differs([kind(lines) for lines in runs_of(test, saved)], expected), test)


if __name__ == "__main__":
    unittest.main()
