"""Corners that the other tests left out. chip/quality/planted.py found them: a bug planted there went unnoticed. Most use all three groups, because the wiring around them differs."""

import functools
import itertools
import random
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from arch.lanes import data_room
from arch.machine import Fault
from chip import host
from chip.asm import OPS, image
from chip.cosim import PINS, compare, model
from chip.tests import test_loader, test_wild
from chip.tests.test_loader import BEGIN, CLEAR, READ, START, data
from chip.tests.test_wild import PERIOD, Bench

HIGH = [1] * 7


def told(m, group=None, lane=None):
    """Values of the records of one group or lane, or of all."""
    who = [m.contexts[r[1]] for r in m.records]
    return [r[3] for r, c in zip(m.records, who) if group in (None, c.group) and lane in (None, c.index)]


class AgainstTheModel(unittest.TestCase):
    def test_every_shared_register_from_every_side(self):
        """`put` replaces, `post` adds, the host replaces. Nobody sees a value before its clock, and no other register changes."""
        rng = random.Random(41)
        for n in range(8):
            for how in ("put", "post", "host"):
                for writer in range(3):
                    old, new = rng.randrange(65536), rng.randrange(65536)
                    reads = f"sleep 24\nget S {n}\nhost byte S\nsleep 40\nget S {n}\nhost byte S"
                    write = f"set A {old}\npost A {n}\nset A {new}\nsleep 40\n{'sleep 1' if how == 'host' else f'{how} A {n}'}"
                    dump = "sleep 160\n" + "\n".join(f"get A {i}\nget B {i + 1}\nhost mask A B" for i in (0, 2, 4, 6))
                    program = [(f"if B != 0 other\n{write if g == writer else 'sleep 1'}\ngoto end\nother: {reads}\nend: sleep 1", 2) for g in range(3)]
                    program[(writer + 1) % 3] = (program[(writer + 1) % 3][0] + f"\nif B != 0 out\n{dump}\nout: sleep 1", 2)
                    m = compare(program, [HIGH] * 330, says={60: (False, n, new)} if how == "host" else None)
                    after = new if how != "post" else old | new
                    self.assertEqual(told(m, lane=1), [old] * 3 + [after] * 3)
                    self.assertEqual(told(m, lane=0), [(after if n == i else 0) | (after if n == i + 1 else 0) << 16 for i in (0, 2, 4, 6)])

    def test_words_for_every_group_and_lane(self):
        """A word waits for its own group, whatever the host tells the others meanwhile."""
        rng = random.Random(42)
        for lanes in (1, 2, 4):
            for first in range(3):
                words = [[rng.randrange(65536) for _ in range(lanes)] for _ in range(3)]
                text = "\n".join(f"if B != {j} l{j}\nsleep {60 + 40 * j}\ntake A\nhost byte A\nl{j}: sleep 1" for j in range(lanes))
                says = {}
                for j in range(lanes):
                    for i in range(3):
                        g = (first + i) % 3
                        says[12 + 130 * j + 4 * i] = (True, g, words[g][j])
                        says[40 + 130 * j + 4 * i] = (False, g, rng.randrange(65536))
                text = text.replace("sleep 60", "sleep 80").replace("sleep 100", "sleep 210").replace("sleep 140", "sleep 340").replace("sleep 180", "sleep 470")
                m = compare([(text, lanes)] * 3, [HIGH] * 700, says=says)
                for g in range(3):
                    self.assertEqual(told(m, g), words[g])

    def test_edges_late_in_the_clocks_round(self):
        rng = random.Random(43)
        for start in (32700, 65400):
            for _ in range(6):
                level, pads = list(HIGH), []
                for t in range(400):
                    if t % 9 == 0:
                        level[rng.randrange(7)] ^= 1
                    pads.append(list(level))
                pins = rng.sample(PINS, 7)
                m = compare(["\n".join(f"sleep {rng.randrange(20, 60)}\nedge A {p}\nhost byte A" for p in pins[g:] + pins[:g]) for g in range(3)], pads, start=start)
                self.assertGreater(len({r[3] for r in m.records}), 8)

    def test_one_bit_in_common(self):
        for i in range(16):
            for a, s in ((1 << i, 1 << i), (1 << i, 65535 ^ 1 << i)):
                text = f"set A {a}\nset S {s}\nif A & S yes\nhost byte 0\ngoto end\nyes: host byte 1\nend: sleep 1"
                self.assertEqual([r[3] for r in compare([text, "", text], [HIGH] * 40).records], [int(a == s)] * 2)

    def test_lanes_that_drive_different_pins_on_the_same_clock(self):
        """Timed ones all at once, and one that drives at that moment without waiting. Every lane lets go of every pin, pulls it up and pulls it down while each other lane acts on another pin."""
        rng = random.Random(47)
        for n in range(105):
            now, turn, kind = n % 5, n // 5 % 7, n // 35
            pins, lines = [PINS[(turn + j * (1 + now)) % 7] for j in range(4)], []
            at = 120 + (now if now < 4 else 2)
            for j, p in enumerate(pins):
                then = "1Z0"[(kind + j) % 3]
                first = {"1": "0", "0": "1", "Z": rng.choice("01")}[then]
                last = f"set A {at - 1}\nuntil A\ndrive {p} {then}" if j == now else f"set A {at}\ndrivet {p} {then} A"
                lines.append(f"if B != {j} l{j}\ndrive {p} {first}\n{last}\nl{j}: sleep 1")
            program = [("\n".join(lines), 4), "", ""] if n % 2 else ["", "", ("\n".join(lines), 4)]
            m = compare(program, [HIGH] * 160)
            self.assertFalse(m.faults)
            self.assertFalse(any(c.late for c in m.contexts))
            pads = [clock[0] for clock in model(program, [HIGH] * 160, 3, 4)[0]]
            last_move = max(t for t in range(1, 160) if pads[t] != pads[t - 1])
            self.assertEqual(sum(a != b for a, b in zip(pads[last_move], pads[last_move - 1])), 4, "all four pins move on the same clock, or this test tests nothing")

    def test_an_edge_on_any_clock_around_the_wrap(self):
        """Its clock is stored as it is, also when that is 65,535 or 0."""
        for at in range(50, 70):
            m = compare([("wait p3 0\nwhen A\nedge B p3\nsleep 20\nedge S p3\nhost mask A B\nhost byte S", 1)] * 3, [[1, 1, 1, int(t < at), 1, 1, 1] for t in range(140)], start=65476)
            clock = (65476 + at + 2) & 0xFFFF
            self.assertEqual(sorted(r[3] for r in m.records), sorted([clock, clock << 16 | clock] * 3))

    def test_the_newest_edge_is_remembered_after_a_wait_that_gave_up(self):
        """`when` in every lane, after a `waitt` or `samplet` that did not get what it asked for."""
        for gap in range(0, 9, 2):
            for how in ("waitt p1 0 S out", "samplet p1 S", "sleep 1"):
                text = f"wait p1 1\nset S 2\nsleep {gap + 1}\n{how}\nout: when A\nhost byte A"
                m = compare([(text, k) for k in (4, 2, 1)], [[1, int(t > 30), 1, 1, 1, 1, 1] for t in range(160)])
                self.assertEqual(len(m.records), 7)

    def test_program_and_data_meet_anywhere_in_the_memory(self):
        """The program from the bottom, data from the top. All data words go to the host or into a sum, the two nearest the program are also written, and jumps cross the middle."""
        rng = random.Random(58)
        for n in (100, 126, 127, 128, 129, 130, 191, 253, 254):
            room = data_room(n)
            with self.subTest(instructions=n, data=room):
                self.assertEqual(room, 256 if n < 128 else 2 * (255 - n))
                data = {a: rng.randrange(65536) for a in range(room)}
                near = room - 1
                use = ["goto far", "back: host mask A B", *[f"st A 0 {near}", f"ld S 0 {near}", "host byte S", f"st B 0 {near - 1}", f"ld S 0 {near - 1}", "host byte S"],
                       f"set A {room}", "mov S 0", "sum: sub A 1", "ld B A 0", "xor S B", "if A != 0 sum", "host mask S A", "goto end"]
                last = [f"far: ld A 0 {near - 1}", f"ld B 0 {near}", "goto back", "end: sleep 1"]
                text = "\n".join(use + ["add S 1"] * (n - len(use) - len(last)) + last)
                for lanes in (1, 4):
                    m = compare([(text, lanes, data), ("", 1, {}), ("", 1, {})], [[1] * 7] * (40 * room * lanes // 4 + 900), pace=1)
                    self.assertEqual(len(m.contexts[0].code), n)
                    said = [r[3] for r in m.records if r[1] == 0]
                    self.assertEqual(said[0], data[near - 1] | data[near] << 16)
                    after = {**data, near: data[near - 1], near - 1: data[near]}
                    if lanes == 1:
                        self.assertEqual(said[1:], [data[near - 1], data[near], functools.reduce(lambda x, y: x ^ y, after.values())])

    def test_data_that_would_hit_the_program_is_refused(self):
        text = "add S 1\n" * 197 + "ld A 0 {}"
        self.assertEqual(data_room(198), 114)
        compare([(text.format(113), 1, {113: 7}), ("", 1, {}), ("", 1, {})], [[1] * 7] * 260)
        for bad in (lambda: image(PINS, [(text.format(0), 1, {114: 7})]), lambda: model([(text.format(0), 1, {114: 7})], [[1] * 7] * 10), lambda: image(PINS, ["add S 1\n" * 256])):
            self.assertRaises(Fault, bad)
        full = "add S 1\n" * 254                  # 255 instructions leave no room at all
        for bad in (text.format(114), text.format(255), text.format(0).replace("ld A", "st A").replace(" 0 0", " 0 114"), full + "ld A B 0", "set A 42\nst A 0 254\n" + "add A 0\n" * 126 + "host byte 17"):
            self.assertRaises(Fault, image, PINS, [bad])                        # a fixed address inside the program (I-052)
            self.assertRaises(Fault, model, [(bad, 1, {}), ("", 1, {}), ("", 1, {})], [[1] * 7] * 10)
        computed = "set B 114\n" + text.format(0).replace("ld A 0 0", "ld A B 0").replace("add S 1\n", "", 1)
        image(PINS, [computed])                                                 # only the model can notice this one, while it runs
        self.assertRaises(ValueError, model, [(computed, 1, {}), ("", 1, {}), ("", 1, {})], [[1] * 7] * 260)

    def test_loops_of_every_length(self):
        for n in range(1, 16):
            times = (1, 2, 16, 17, 31, 128, 255)[n % 7]
            m = compare([(f"loop {n} {times}\n" + "add A 1\n" * n + "host byte A", k) for k in (1, 2, 4)], [HIGH] * (n * times * 4 + 80))
            self.assertEqual(told(m), [n * times] * 7)

    def test_loops_of_different_lengths_side_by_side(self):
        """Every lane keeps its own loop while the others begin theirs, and while a word of data that looks like `loop 15 256` comes out of the memory."""
        rng = random.Random(49)
        looks = {1: OPS["loop"] << 4 | 0x7F >> 1, 0: 0x7F8F}                        # both halves of a memory word
        for _ in range(6):
            loops = [(rng.randrange(3, 14), rng.randrange(2, 20)) for _ in range(4)]
            lines = ["".join(f"if B == {j} l{j}\n" for j in (1, 2, 3)) + "goto l0"]
            for j, (n, times) in enumerate(loops):
                lines.append(f"l{j}: sleep {rng.randrange(1, 60)}\nloop {n} {times}\nadd A 1\nld S 0 {rng.randrange(2)}\n" + "add A 1\n" * (n - 2) + "host byte A\ngoto end")
            m = compare([("\n".join(lines) + "\nend: sleep 1", 4, looks), "", ("loop 2 250\nadd A 1\nld S 0 0\nhost byte A", 1, looks)], [HIGH] * 1700)
            self.assertEqual([told(m, 0, j) for j in range(4)], [[(n - 1) * times] for n, times in loops])
            self.assertEqual(told(m, 2), [250])

    def test_two_values_and_a_pause(self):
        """`host KIND X Y @N` takes N clocks, or the 2 that it needs, and one turn at least."""
        for n in (1, 2, 3, 4, 5, 8, 9, 33, 64):
            text = f"set A 7\nsleep 8\nhost mask A B @{n}\nhost byte 1"
            m = compare([(text, 1), (text, 2), (f"if B < 2 end\n{text}\nend: sleep 1", 4)], [HIGH] * 120)      # two lanes of four, or the records would not fit
            for g, k in enumerate((1, 2, 4)):
                for j in range(k)[-2:]:
                    first, second = [r[0] for r in m.records if (m.contexts[r[1]].group, m.contexts[r[1]].index) == (g, j)]
                    self.assertEqual(second - first, -(-max(n, 2) // k) * k, (n, k, j))

    def test_a_pin_that_arrives_on_the_deadline_in_every_lane(self):
        """The same as in test_cosim.py, but with deadlines on every turn. The lane whose turn comes next has already begun to fetch when pin and deadline meet."""
        text = "add A {at}\nwaitt p0 1 A late\nhost byte 1\ngoto end\nlate: host byte 2\nend: sleep 1"
        for at in range(40, 44):
            for edge in range(at - 4, at + 2):                                      # the chip sees it two clocks later
                m = compare([(text.format(at=at), k) for k in (4, 2, 1)], [[int(t >= edge)] + [1] * 6 for t in range(100)])
                self.assertEqual(told(m), [1 if edge + 2 <= at else 2] * 7, (at, edge))

    def test_when_still_knows_the_pin_after_a_wait_for_a_clock(self):
        """`when` speaks of the newest wait for a pin. Waiting for a clock after it, also to sample or to drive, changes nothing, in any lane."""
        for then in ("until S", "samplet p1 S", "drivet p2 0 S"):
            for edge in range(47, 54):
                m = compare([(f"set S 60\nwait p0 0\n{then}\nwhen B\nhost byte B", k) for k in (4, 2, 1)], [[int(t < edge)] + [1] * 6 for t in range(100)])
                self.assertEqual(told(m), [edge + 2] * 7, then)
                self.assertFalse(any(c.late for c in m.contexts))

    def test_two_lanes_that_want_different_things_of_one_pin(self):
        """On every pin, for every pair of lanes: the lower one wins, whether it drives or lets go."""
        both = ("Z1", "Z0", "1Z", "0Z", "10", "01")
        for low in range(4):
            for high in range(low + 1, 4):
                program, moves = [], {}
                for g in range(3):
                    lines = [f"if B == {low} low\nif B == {high} high\ngoto end"]
                    for name, who in (("low", 0), ("high", 1)):
                        lines.append(f"{name}: sleep 1")
                        for i, p in enumerate(PINS):
                            at = 60 + 150 * g + 20 * i
                            want = both[(i + 2 * g + low + high) % 6]
                            moves[at] = (i, want[0])
                            lines.append(f"set A {at}\ndrivet {p} {want[who]} A")
                        lines.append("goto end")
                    program.append(("\n".join(lines) + "\nend: sleep 1", 4))
                pads = [clock[0] for clock in model(program, [HIGH] * 520, 3, 4)[0]]
                compare(program, [HIGH] * 520)
                for at, (i, want) in moves.items():
                    self.assertEqual(pads[at][6 - i], want, (low, high, at))      # pin 6 comes first


    def test_one_lane_drives_now_and_another_on_schedule(self):
        """The same pin on the same clock, for every pin, every two lanes and every two levels: the lower lane wins. The planned clock also falls
        on the three clocks around that, where the later one wins. Codex Desktop found that this was missing (M-0278)."""
        met = 0
        for now, later in ((i, j) for i in range(4) for j in range(4) if i != j):
            for first, second in ((x, y) for x in "01Z" for y in "01Z" if x != y):
                at_once, planned, at, events = [], [], 100, []
                for pin in PINS:
                    for k in range(4):
                        at_once.append(f"set S {at}\nuntil S\ndrive {pin} {first}")
                        planned.append(f"set A {at + 1 + k}\ndrivet {pin} {second} A")
                        issued = at + ((now - at) % 4 or 4)             # the first turn after `until`
                        events.append((pin, at + 1 + k, issued))
                        at += 40
                text = f"if B == {now} now\nif B == {later} later\ngoto end\nnow: " + "\n".join(at_once) + "\ngoto end\nlater: " + "\n".join(planned) + "\nend: sleep 1"
                m = compare([(text, 4)], [HIGH] * (at + 20))
                self.assertFalse(m.faults)
                self.assertFalse([c for c in m.contexts if c.late])
                trace = [row[0][::-1] for row in model([(text, 4)], [HIGH] * (at + 20))[0]]
                for pin, clock, issued in events:
                    wins = second if clock > issued or clock == issued and later < now else first
                    self.assertEqual(trace[max(clock, issued) + 3][PINS.index(pin)], wins, (now, later, first, second, pin, clock))
                    met += clock == issued
        self.assertEqual(met, 12 * 6 * 7)

    def test_every_lane_lets_go_of_every_pin(self):
        """With a plain `drive`, one lane after the other. `drivet` has a path of its own and is tested elsewhere."""
        steps = "\n".join(f"drive {p} 0 @8\ndrive {p} 1 @8\ndrive {p} Z @8" for p in PINS)
        program = [(f"set S {60 + 800 * g}\nnext: if B == 0 go\nsub B 1\nadd S 200\ngoto next\ngo: until S\n{steps}", 4) for g in range(3)]
        m = compare(program, [HIGH] * 2500)
        trace = [row[0][::-1] for row in model(program, [HIGH] * 2500)[0]]                  # pin 0 first
        self.assertFalse(m.faults)
        for i, _ in enumerate(PINS):
            seen = [k for k in range(1, 2500) if trace[k][i] != trace[k - 1][i]]
            self.assertEqual([trace[k][i] for k in seen], ["0", "1", "Z"] * 12, i)          # three groups of four lanes
            self.assertTrue(all(row.count("Z") >= 6 for row in trace))


class AtTheHostsWires(test_loader.Loader):
    """With a fast host."""

    PROGRAM = image(PINS, ["drive p1 1\nsleep 30\ndrive p1 0"])

    def starts(self, *sections, extra=(), again=False):
        pins, _ = self.play([BEGIN] + data(b"".join(sections)) + list(extra) + [START] + ([0, START] if again else []) + [0] * 12)
        return any(int(p[:7], 2) for p in pins)

    def test_an_image_that_is_not_complete_does_not_start(self):
        # Everything twice. First the settings let every pin float, so only a lane that runs drives one. Then they drive p5 from the start on, so a chip
        # that starts shows it even if no group has a program (I-200, found by Astra: one that took a program for group 3 for a program started, unseen,
        # and would not take the next image). For a while the second kept the place of the first, and a chip that does not start if the settings come
        # last and float every pin passed (I-211, found by Astra). A complete image must have its lane drive p1: p5 alone says nothing about the lanes
        for idle in ({}, {"p5": "0"}):
            whole = image(PINS, ["drive p1 1\nsleep 30\ndrive p1 0"], idle)
            settings, code = whole[:6], whole[6:]
            aside = bytes([0, 128, 2]) + bytes(8)                           # two words of data at address 128
            for sections in ((settings, code), (code, settings), (settings, aside, code)):
                pins, _ = self.play([BEGIN] + data(b"".join(sections)) + [START] + [0] * 12)
                self.assertTrue(any(p[:7][6 - PINS.index("p1")] == "1" for p in pins), (idle, sections))
            for name, sections, extra in (("no settings", [code], ()), ("no program", [settings], ()), ("only data", [settings, aside], ()), ("data after the program", [settings, code, aside], ()),
                                          ("half a header", [settings, code], data([0])), ("two thirds of a header", [settings, code], data([0, 0])), ("a program begun again", [settings, code], data([0, 0, 9])),
                                          ("half a word", [settings, code], data([0, 0, 1, 7, 7])), ("half the settings", [code, settings], data([0x20, 0, 1, 0])),
                                          *((f"for group {g}, which does not exist", s, ()) for g in (3, 4, 15) for s in ([settings, bytes([g]) + code[1:]], [bytes([g]) + code[1:], settings]))):
                for again in (False, True):                                 # asking twice must not help
                    with self.subTest(name, again=again, idle=idle):
                        self.assertFalse(self.starts(*sections, extra=extra, again=again))

    def test_settings_without_a_program_drive_nothing(self):
        """An image may ask for levels before the first instruction. Without any program it is not complete, so the pins stay free."""
        settings = image(PINS, [""], {"p3": "1", "p5": "0"})[:6]
        code = image(PINS, ["sleep 4000"])[6:]
        self.assertTrue(self.starts(settings, code))
        self.assertTrue(self.starts(settings, bytes([1]) + code[1:]))
        for again in (False, True):
            self.assertFalse(self.starts(settings, again=again))
            self.assertFalse(self.starts(settings, bytes([0, 128, 2]) + bytes(8), again=again))

    def test_a_section_for_a_place_that_does_not_exist(self):
        """A section that begins with 10 to 1F or 30 to 3F never ends: the chip takes all that follows for that section. So such an image
        does not start, wherever the section stands, and a complete one that follows starts as usual. Of a first byte the chip looks at
        the low six bits, so the same holds for 50, 70, 90, D0 and FF (I-138, found by Astra: this said that no other first byte stops
        an image). First bytes whose low six bits are 03 to 0F or 21 to 2F do not stop one: the next test."""
        settings, code = image(PINS, ["drive p1 1"])[:6], image(PINS, ["drive p1 1"])[6:]
        self.assertTrue(self.starts(settings, code))
        for where in (0x10, 0x11, 0x17, 0x1F, 0x30, 0x32, 0x3F, 0x50, 0x70, 0x90, 0xD0, 0xFF):
            odd = bytes([where, 0, 1]) + bytes(4)
            for sections in ((odd, settings, code), (settings, odd, code), (settings, code, odd)):
                self.assertFalse(self.starts(*sections), hex(where))
                pins, _ = self.play([BEGIN] + data(b"".join(sections)) + [START, 0, BEGIN] + data(settings + code) + [START] + [0] * 12)
                self.assertEqual(pins, ["0000010" * 2], hex(where))

    def test_a_section_that_is_thrown_away_or_taken_for_the_settings(self):
        """I-121, found by Astra: not every section that the manual does not name stops an image. One for a memory that does not exist, 03
        to 0F, is counted to its end and thrown away, and the image starts with the memories that exist as they were sent. 21 to 2F are
        taken for the settings, whatever their address and count say (chip/MANUAL.md, "Only the bytes of the table").

        I-137, found by Astra: the settings of this image used to be all zeros, so a chip that took a section 21 for settings and did
        nothing with what it said passed. Now they give p3 a first level of 1, which the pins show from the start on. And the top two
        bits of the first byte are not looked at either: 43 is thrown away like 03, and 60 and E1 are settings like 20 and 21."""
        whole = image(PINS, ["drive p1 1"], idle={"p3": "1"})
        settings, code = whole[:6], whole[6:]
        self.assertEqual(settings[3:5], bytes([8, 8]))                      # the level of p3, and that it is driven
        runs = lambda *sections: self.play([BEGIN] + data(b"".join(sections)) + [START] + [0] * 12)[0]
        want = runs(settings, code)
        self.assertEqual(want[-1], "0001010" * 2)
        self.assertEqual(runs(bytes([0x20, 0, 1, 0, 0, 0]), code)[-1], "0000010" * 2)             # what settings of zeros give: p3 is left alone
        for where in (*range(0x03, 0x10), 0x43, 0xCF):
            lost = bytes([where, 0, 2]) + bytes([0xFF] * 8)                 # two words that would spoil the program in any memory that took them
            for sections in ((lost, settings, code), (settings, lost, code), (settings, code, lost)):
                self.assertEqual(runs(*sections), want, hex(where))
        for where in (0x21, 0x2F, 0x60, 0xE1):
            self.assertEqual(runs(bytes([where, 5, 9]) + settings[3:], code), want, hex(where))
            self.assertEqual(runs(code, bytes([where, 5, 9]) + settings[3:]), want, hex(where))
        self.assertEqual(runs(code), [])                                    # and without any settings nothing starts
        # The image above has the same byte for the levels and for the driven pins, and one lane in each group. Chips that took each of the three
        # bytes of the settings wrongly passed it, one after the other (I-153, I-178, I-191, I-198, I-199, all found by Astra). So SETTINGS is
        # sent as well, under each tag and on both sides of the program. The pins show the first two bytes, and each lane of each group tells
        # the host that it is there. (Two bits a group say the number of lanes less one: 0, 1 or 3, since a group has 1, 2 or 4 lanes)
        code = image(PINS, ["host byte B"] * 3)[6:]
        for level, driven, lanes in self.SETTINGS:
            for where in (0x20, 0x21, 0x2F, 0x60, 0xE1):
                section = bytes([where, *((0, 1) if where == 0x20 else (5, 9)), level, driven, lanes])
                for content in (section + code, code + section):
                    with self.subTest(hex(where), level=hex(level), driven=hex(driven), lanes=bin(lanes), first=hex(content[0])):
                        pins, read = self.play([BEGIN] + data(content) + [START] + [0] * 40 + [READ] * 60)
                        self.assertEqual(pins[-1], f"{driven:07b}{level & driven:07b}")
                        self.assertEqual(sorted((g, k, v) for _, g, k, _, (v,) in host.records(read)), [(g, k, k) for g in range(3) for k in range((lanes >> 2 * g & 3) + 1)])

    # (level of each pin, pins to drive, lanes less one in two bits a group). Chosen so that no used bit can be taken for another one
    SETTINGS = (0x34, 0x35, 0x04), (0x29, 0x76, 0x3C), (0x71, 0x7F, 0x03), (0x1F, 0x7F, 0x35), (0x4C, 0x5B, 0x11), (0x05, 0x68, 0x10)

    def test_the_settings_tell_every_bit_from_every_other(self):
        """About SETTINGS, not about the chip. For each of the 20 used bits and each other bit of the three bytes there is a set in which the two
        differ and one in which they are the same, and a level counts only where its pin is driven, since the bench shows it only there. So a
        chip that takes one of the 20 for another, for its opposite, or for a constant shows something else in the test above."""
        bits = lambda values: [v >> k & 1 for v in values for k in range(8)] + [0]                   # the last one is the constant
        used = [*range(7), *range(8, 15), *range(16, 22)]
        for k in used:
            shown = [b for b in map(bits, self.SETTINGS) if k >= 8 or b[k + 8]]
            for other in range(25):
                if other != k:
                    self.assertEqual({b[k] == b[other] for b in shown}, {True, False}, (k, other))

    def test_a_group_runs_only_if_its_last_section_is_its_program(self):
        """For every group, beside another one that is complete. The program of an earlier image still lies in the memory and must not run."""
        for g in range(3):
            other = (g + 1) % 3
            parts = lambda programs: (image(PINS, programs)[:6], {k: s for k, s in self.sections(image(PINS, programs)[6:])})
            settings, old = parts([f"drive p{k} 1" for k in range(3)])
            aside = bytes([g, 128, 2]) + bytes(8)
            first = [BEGIN] + data(settings + b"".join(old.values())) + [START] + [0] * 12 + [CLEAR, 0]
            for name, mine, runs in (("only data", aside, False), ("the program before its data", old[g] + aside, False), ("the data before its program", aside + old[g], True), ("only the program", old[g], True)):
                for sections in (mine + old[other], old[other] + mine):
                    with self.subTest(name, group=g):
                        pins, _ = self.play(first + [BEGIN] + data(settings + sections) + [START] + [0] * 12)
                        self.assertEqual({k for p in pins[-1:] for k in range(3) if p[6 - k] == "1"}, {other} | ({g} if runs else set()))

    @staticmethod
    def sections(content):
        """(group, bytes) of each section, without the settings"""
        while content:
            size = 3 + 4 * (content[2] or 256)
            yield content[0], content[:size]
            content = content[size:]

    def test_status_of_every_group_while_a_word_waits(self):
        """A word for one group takes away the room in that group alone, until a lane takes it."""
        for g in range(3):
            program = image(PINS, ["sleep 60\ntake A\nsleep 60"] * 3)
            ask = [0x70, 0x71, 0x72]
            _, read = self.play([BEGIN] + data(program) + [START] + [0] * 4 + ask + data([g, 5, 0]) + [0] + ask + [0] * 70 + ask)
            self.assertEqual(read, [3] * 3 + [1 if k == g else 3 for k in range(3)] + [3] * 3, g)

    def test_status_shows_a_lost_record_on_the_next_clock(self):
        """Asked on every clock. The model says when the fifth record finds the queue full."""
        for g in range(3):
            for wait in (1, 2, 5):
                programs = [f"sleep {wait}\n" + "host byte 1\n" * 5 + "sleep 9" if k == g else "sleep 200" for k in range(3)]
                lost = model(programs, [HIGH] * 60)[2].full
                _, read = self.play([BEGIN] + data(image(PINS, programs)) + [START] + [0x70 + g] * 60)
                self.assertEqual([r >> 2 & 1 for r in read].index(1), lost + 1, (g, wait))

    def test_from_a_fast_host_to_a_slow_one(self):
        """03 while the chip runs, also in the middle of a message: the slow host's first message counts from its beginning."""
        program = image(PINS, ["set B 22136\nwait: get A 1\nif A != B wait\ndrive p1 1"])
        # each byte is on the wires one clock before uio[7] changes and stays for the six clocks after it, as the manual asks of a slow host. Found by the watcher
        slowly = lambda content: [(level << 8) | b for i, b in enumerate(content) for level in [i % 2] + [(i + 1) % 2] * 6]
        for begun in ([], [0x11], [0x11, 0x34], [0x11, 0x34, 0x12]):
            talk = [BEGIN] + data(program) + [START] + [0] * 9 + data(begun) + [0] * 4 + [0x03] * 6
            pins, _ = self.play(talk + slowly([0x11, 0x78, 0x56]) + [0x156] * 40)
            self.assertEqual(pins, ["0000010" * 2], begun)
            pins, _ = self.play(talk + slowly([0x11, 0x79, 0x56]) + [0x156] * 40)
            self.assertEqual(pins, [], begun)

    def test_an_image_for_one_group_alone(self):
        for g in range(3):
            settings, code = image(PINS, [""])[:6], image(PINS, ["drive p1 1"])[6:]       # no section at all for the other groups
            content = settings + bytes([g]) + code[1:]
            pins, _ = self.play([BEGIN] + data(content) + [START] + [0] * 12)
            self.assertEqual(pins, ["0000010" * 2], g)

    def test_start_without_begin(self):
        """Each trace that must start nothing is also played with only the byte that makes it wrong put right, and that one must start the
        program and drive p1. I-152, found by Astra: with the address of the program wrong in the trace, nothing could start either way,
        the test passed and no longer noticed a chip that starts on 82"""
        def nothing(trace, right):
            pins, _ = self.play(trace)
            self.assertFalse(any(int(p[:7], 2) for p in pins), trace)
            pins, _ = self.play(right)
            self.assertTrue(any(int(p[:7], 2) for p in pins), right)
        trace = data(self.PROGRAM) + [START] + [0] * 12
        nothing(trace, [BEGIN] + trace)
        trace = [BEGIN] + data(self.PROGRAM) + [START] + [0] * 9 + [CLEAR, 0, START] + [0] * 12
        pins, _ = self.play(trace)
        self.assertEqual(int(pins[-1][:7], 2), 0, "cleared, so there is nothing to start")
        pins, _ = self.play(trace[:trace.index(CLEAR)] + [0] * 15)
        self.assertNotEqual(int(pins[-1][:7], 2), 0, "and without the 01 it runs")
        for begin, start in ((0x80 | BEGIN, START), (BEGIN, 0x80 | START)):     # the codes of a slow host mean nothing here
            trace = [begin] + data(self.PROGRAM) + [start] + [0] * 12
            nothing(trace, [BEGIN] + trace[1:-13] + [START] + [0] * 12)
        # and after the 82 the image is still there to be started: the same trace with a 02 at its end runs. So the image of that very trace
        # was right, which the trace beside it cannot show (I-152 again, found by Astra's replay: an address wrong in this trace alone)
        pins, _ = self.play(trace + [START] + [0] * 12)
        self.assertTrue(any(int(p[:7], 2) for p in pins), "the image of the trace with 82 was not one that could start")

    def test_commands_that_do_not_exist_do_nothing(self):
        """Also `begin` and `start` while the chip runs, and messages for groups that do not exist."""
        content = image(PINS, ["loop 3 30\ndrive p1 1 @3\ndrive p1 0 @3\nadd A 1\nhost mask A B", "sleep 380\ntake A\nhost byte A", "sleep 380\nget A 1\nhost byte A"])
        talk = lambda odd: ([BEGIN] + data(content) + [START] + [0] * 4 + [0x101, 0x134, 0x112, 0x111, 0x178, 0x156] + odd + [0] * (400 - len(odd)) + [READ] * 24 + [0x70, 0x71, 0x72])
        want = self.play(talk([]))
        self.assertEqual([r[4] for r in host.records(want[1])], [(30, 0), (0x1234,), (0x5678,)])
        odd = [c for c in range(256) if c not in (CLEAR, READ, 0x03)]
        pins, read = self.play(talk(odd))
        self.assertEqual((pins, read[8:]), want, "the first eight bytes answer 70 to 77")
        self.assertEqual(read[:8], [0b11, 0b01, 0b11, 0, 0, 0, 0, 0], "group 1 has no room, since its word still waits, and groups 3 to 7 do not exist")
        # I-202, found by Astra: those eight were not looked at. And the same questions while a record waits, and in the middle of one: a chip
        # that shows the record where the question is about no group gave the right 0 above, because nothing waited there
        ask = [*range(0x70, 0x78)]
        _, read = self.play([BEGIN] + data(image(PINS, ["host byte 7", "sleep 4000", "sleep 4000"])) + [START] + [0] * 30 + ask + [READ] * 2 + ask + [READ] * 4)
        self.assertEqual(read[:8] + read[10:18], [0b10, 0b11, 0b11, 0, 0, 0, 0, 0] * 2)
        self.assertEqual([r[:3] + r[4:] for r in host.records(read[8:10] + read[18:])], [(1, 0, 0, (7,))])
        for where in (*range(3, 16), *range(0x20, 0x40)):
            self.assertEqual(self.play(talk(data([where, 0xAA, 0x55]))), want, hex(where))


    def test_an_image_and_a_message_with_pauses_and_commands_in_between(self):
        """"With nothing to say the host sends 00", also in the middle of an image or of a message, and "a command that the table does not have does
        nothing" there either. The test above sends such commands only while the chip runs and between messages. Here every command but 01, 02,
        03, 10 and 60 comes once in the middle of a section and once in the middle of a message, 02 and 10 in the middle of a message as well,
        and a pause after every other byte. So the 02 that starts the chip also comes well after the last data byte, when uio[7] has long been
        low inside the chip. The first value that a lane sees is the whole word, and it sees no other."""
        odd = [c for c in range(256) if c not in (CLEAR, START, 0x03, BEGIN, READ)]
        between = lambda content, first: [b for i, byte in enumerate(data(content)) for b in (byte, *(first if i == 0 else [0] * 5))]
        content = image(PINS, ["take A\nhost byte A\ntake A\nhost byte A", "w: get A 3\nif A == 0 w\nhost byte A", "drive p1 1\nsleep 4000"], {"p5": "0"})
        talk = [BEGIN] + between(content, odd) + [START] + [0] * 9 + between([0x00, 0x34, 0x12], odd + [START, BEGIN]) + between([0x13, 0x78, 0x56], [0] * 5)
        pins, read = self.play(talk + [0] * 40 + [READ] * 24)
        self.assertEqual(pins[-1:], ["0100010" + "0000010"])
        self.assertEqual(sorted((g, v) for _, g, _, _, (v,) in host.records(read[-24:])), [(0, 0x1234), (1, 0x5678)])

    def test_another_10_begins_the_image_again(self):
        """Wherever the first one was cut off, nothing of it is left: neither the bytes of a section begun, nor the settings, nor a program. And 01
        ends an image: what follows it is no part of one."""
        old, new = (image(PINS, programs, {"p5": "0"}) for programs in (["drive p0 1", "drive p2 1", "drive p3 1"], ["drive p1 1"]))
        for cut in range(len(old) + 1):
            pins, _ = self.play([BEGIN] + data(old[:cut]) + [BEGIN] + data(new) + [START] + [0] * 12)
            self.assertEqual(pins[-1:], ["0100010" + "0000010"], cut)
        for first, second in ((new[:6], new[6:]), (new[6:], new[:6])):
            for between in ([BEGIN], [CLEAR, 0], [CLEAR, 0, BEGIN]):
                self.assertFalse(any(int(p[:7], 2) for p in self.play([BEGIN] + data(first) + between + data(second) + [START] + [0] * 12)[0]), between)
        for cut in range(len(new) + 1):
            self.assertFalse(any(int(p[:7], 2) for p in self.play([BEGIN] + data(new[:cut]) + [CLEAR, 0] + data(new) + [START] + [0] * 12)[0]), cut)


class AtASlowHostsWires(test_wild.Wild):
    @staticmethod
    def look_all_the_time(b, begin):
        """Look at uo every quarter of a clock from `begin` until now, and say how often that was. Before I-201, found by Astra, the test below looked
        only four clocks after each byte, and a chip whose answer was gone on the clock that took the byte passed"""
        times = range(begin, b.now, PERIOD // 4)
        for at in times:
            b.events.append((at, 20, b.asked))
            b.asked += 1
        return len(times)

    def test_the_answer_holds_still_until_the_next_question(self):
        """Twice, without and with messages whose data bytes would be questions if they were commands. Those nine bytes change on which edge of uio[7]
        each later byte comes. While only the run with them was here, every message was complete on a rising edge, and a chip that lost its
        answer on a message complete on a falling one passed (I-210, found by Astra)"""
        for asks_nothing in ([], [*host.slow(host.share(3, 0xF170)), *host.slow(host.share(3, 0xE060)), *host.slow(host.share(3, 0x72F2))]):
            looks = []
            b = Bench(random.Random(44))
            b.wake()
            b.talk(host.slow(host.load(image(PINS, ["host mask A B", "host byte 170"]))), 5 * PERIOD)
            b.now += 30 * PERIOD
            for question in (host.READ, host.STATUS, host.READ, host.STATUS + 1):
                b.ask(1, 5 * PERIOD, question)
                begin, asked = b.now, b.asked
                # Not F0 to F7: they are questions. F3 to F7 ask for the status of groups that do not exist; the watcher names them command_unknown,
                # and the chip answers 00 to them, so they change the answer as a question does (I-157, found by Astra). The next test asks them
                odd = [0x80 | c for c in range(128) if c not in (host.CLEAR, host.READ) and c >> 3 != host.STATUS >> 3]
                for byte in [*host.slow(host.share(3, 0x1234)), *asks_nothing, *host.slow(host.send(2, 7)), *odd]:
                    b.byte(byte, 6 * PERIOD, answer=True)
                self.look_all_the_time(b, begin)
                looks.append(1 + b.asked - asked)
            got, _, _ = self.play(b)
            self.assertEqual(len(got), sum(looks))
            # in the order of time, so those of one question stand together
            answers = [got[sum(looks[:i]):sum(looks[:i + 1])] for i in range(4)]
            self.assertEqual([len(set(a)) for a in answers], [1] * 4)
            self.assertEqual(len({a[0] for a in answers}), 3)

    def test_a_question_about_a_group_that_does_not_exist_is_answered_with_00(self):
        """F3 to F7, which a slow host of ours never sends and the test above leaves out (I-157, found by Astra). Each takes the place of the
        answer that stood there, like any question, and the answer is 00: no group is ready, runs or has room. F8 is no question and changes
        nothing. Then the group that does exist is asked again and says what it said before."""
        b = Bench(random.Random(47))
        b.wake()
        b.talk(host.slow(host.load(image(PINS, ["take A"]))), 5 * PERIOD)
        b.now += 30 * PERIOD
        for group in range(3, 8):
            b.ask(1, 5 * PERIOD, host.STATUS)
            b.ask(1, 5 * PERIOD, 0x78)
            b.ask(1, 5 * PERIOD, host.STATUS + group)
            b.ask(1, 5 * PERIOD, 0x78)
        b.ask(1, 5 * PERIOD, host.STATUS)
        got, _, _ = self.play(b)
        self.assertNotEqual(got[0], 0)
        self.assertEqual(got, [got[0], got[0], 0, 0] * 5 + [got[0]])

    def test_a_stop_leaves_the_answer_standing(self):
        """I-143, found by Astra: the test above leaves the stop out of what it sends between two questions, and a chip that forgot its
        answer on a stop passed. The answer to the last question stands until the next question, through a stop as well."""
        for question in (host.STATUS, host.READ):
            b = Bench(random.Random(46))
            b.wake()
            b.talk(host.slow(host.load(image(PINS, ["host mask A B", "host byte 170"]))), 5 * PERIOD)
            b.now += 30 * PERIOD
            b.ask(1, 5 * PERIOD, question)
            begin = b.now
            b.byte(0x80 | host.CLEAR, 6 * PERIOD, answer=True)
            b.byte(0x80 | host.CLEAR, 6 * PERIOD, answer=True)
            # I-154, found by Astra: a chip that showed 00 on just the clock that took the stop passed, because the answer was back when
            # the host looked. So uo is looked at every quarter of a clock as well, from the answer to the question until after both stops
            looks = self.look_all_the_time(b, begin)
            got, _, _ = self.play(b)
            self.assertEqual((len(got), len(set(got))), (3 + looks, 1), (question, sorted(set(got), key=got.index)))
            self.assertNotEqual(got[0], 0, question)

    def test_a_status_that_changes_after_the_question(self):
        """The host sees the status as it was when it asked, also if a lane ends while the question still stands on ui, and while the next question is laid out before the strobe."""
        b = Bench(random.Random(50))
        look = lambda: (b.events.append((b.now, 20, b.asked)), setattr(b, "asked", b.asked + 1))
        b.wake()
        b.talk(host.slow(host.load(image(PINS, ["sleep 400", "sleep 4000", ""]))), 5 * PERIOD)
        b.now += 20 * PERIOD
        b.ask(1, 5 * PERIOD, host.STATUS)
        b.now += 800 * PERIOD
        look()                                                          # the lane has ended long ago, and the answer still says that it runs
        for question in (host.STATUS + 1, host.STATUS, host.STATUS + 2):
            b.lines(0x80 | question)
            b.now += 20 * PERIOD
            look()                                                      # the next question is there, but has not been asked
            b.ask(1, 5 * PERIOD, question)
        self.assertEqual(self.play(b)[0], [3, 3, 3, 3, 3, 2, 2, 2])

    def test_status_names_the_group_for_every_lane(self):
        for what, bit in (("call f 00000000\nf: call f 00000000", 16), ("sleep 20\nset A 9\ndrivet p0 1 A", 8), ("host byte 1\n" * 5, 4), ("sleep 4000", 1)):
            for g in range(3):
                for j in range(4):
                    b = Bench(random.Random(45))
                    b.wake()
                    b.talk(host.slow(host.load(image(PINS, [(f"if B != {j} end\n{what}\nend: sleep 1" if k == g else "sleep 2", 4) for k in range(3)]))), 5 * PERIOD)
                    b.now += 90 * PERIOD
                    for k in range(3):
                        b.ask(1, 5 * PERIOD, host.STATUS + k)
                    self.assertEqual(self.play(b)[0], [2 | bit * (k == g) for k in range(3)], (what, g, j))

    def code(self, op):
        """A lane whose first instruction has this code and every other bit 0, and whose second drives a pin: (the status, the changes at the pins)"""
        good = image(PINS, ["add A 1\ndrive p1 1\nadd A 1\nadd A 1", "sleep 2"])
        b = Bench(random.Random(46))
        b.wake()
        b.talk(host.slow(host.load(good[:9] + (op << 20).to_bytes(4, "little") + good[13:])), 5 * PERIOD)
        b.now += 60 * PERIOD
        b.ask(1, 5 * PERIOD, host.STATUS)
        status, pins, _ = self.play(b)
        return status[0], pins

    def test_all_64_instruction_codes(self):
        """A code that stands for no instruction stops its lane and shows in the status. One that does never shows there. That the lane
        stops, and does not only say so, is seen at a pin that its next instruction would drive (I-128, found by Astra)."""
        known = set(OPS.values())
        for op in range(64):
            status, pins = self.code(op)
            self.assertEqual(bool(status & 16), op not in known or op == OPS["call"], op)                 # here the call calls itself, and that is not allowed
            if status & 16:
                self.assertEqual(pins, [], op)
        self.assertTrue(self.code(OPS["add"])[1])

    def test_a_lane_that_goes_on_after_a_bad_code_would_be_noticed(self):
        """The control of the test above: a chip that reports a code that is no instruction and carries on. Its status is the same, and the pin shows it."""
        lane = (ROOT / "chip/rtl/lane_group.sv").read_text()
        old = "fault[i] <= 1;\n                        stopped[i] <= 1;"
        self.assertEqual(lane.count(old), 1)
        bad = next(op for op in range(64) if op not in OPS.values())
        healthy = self.code(bad)
        with tempfile.TemporaryDirectory() as d:
            Path(d, "lane.sv").write_text(lane.replace(old, "fault[i] <= 1;"))
            mine, self.exe = self.exe, self.around(Path(d, "on.vvp"), [ROOT / "chip/rtl/tt_lanes.sv", Path(d, "lane.sv")])
            try:
                status, pins = self.code(bad)
            finally:
                self.exe = mine
        self.assertEqual((healthy[0] & 16, healthy[1], status & 16), (16, [], 16))
        self.assertTrue(pins)

    def test_stopping_lets_go_of_every_pin_without_a_false_pulse(self):
        """The driver lets go first and the level follows later, whether the host, `rst_n` or `ena` stops the chip. Each pin is high once and low once."""
        for stop in ("host", 16, 17):
            for levels in ("1010101", "0101010", "0000000", "1111111"):
                with self.subTest(stop=stop, levels=levels):
                    b = Bench(random.Random(48))
                    b.wake()
                    b.talk(host.slow(host.load(image(PINS, ["\n".join(f"drive {p} {v}" for p, v in zip(PINS, levels)) + "\nsleep 4000", "", ""]))), 5 * PERIOD)
                    b.now += 60 * PERIOD
                    if stop == "host":
                        b.talk([0x81], 5 * PERIOD)
                    else:
                        b.events.append((b.now, stop, 0))
                        b.now += 20 * PERIOD
                    _, pins, rest = self.play(b)
                    self.assertEqual([p[1:] for p in pins[-2:]], [("1111111", levels[::-1]), ("0000000", "0000000")])
                    self.assertEqual([w for w in rest if w[0] == "DIP"], [])


def load_tests(loader, tests, pattern):
    """Only what is written here, not what the two benches bring along."""
    own = lambda cls: [cls(n) for n in vars(cls) if n.startswith("test_")]
    return unittest.TestSuite(t for cls in (AgainstTheModel, AtTheHostsWires, AtASlowHostsWires) for t in own(cls))


if __name__ == "__main__":
    unittest.main()
