"""The Verilog must do what the model does, on every clock: random programs that use every instruction, and the real ones."""

import random
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from arch.lanes import Lanes
from arch.machine import Fault
from chip import cosim
from chip.asm import image
from arch.firmware import i2c, uart, usb
from chip.cosim import PINS, compare, replay
from evals.far.sample import sample
from evals.threeway import cases


def random_program(rng, lines=60):
    """Labels every few lines, jumps anywhere, and loops over plain instructions only."""
    reg = lambda: rng.choice("ABS")
    x = lambda: rng.choice(["A", "B", "S", str(rng.choice((0, 1, 2, 15, 16, 255, 4095, rng.randrange(4096))))])
    pin = lambda: rng.choice(PINS)
    n = lambda: f" @{rng.choice((1, 1, 2, 3, 5, 12))}" if rng.random() < 0.2 else ""
    wide = lambda: rng.choice((0, 1, 255, 32767, 32768, 65535, rng.randrange(65536)))

    def plain():
        kind = rng.randrange(13)
        if kind < 4:
            return f"{rng.choice(('add', 'sub', 'and', 'or', 'xor', 'mov', 'shl', 'shr', 'mask'))} {reg()} {x()}" + n()
        return [f"set {reg()} {wide()}", f"{rng.choice(('now', 'when'))} {reg()}", f"edge {reg()} {pin()}", f"{rng.choice(('get', 'put', 'post', 'post'))} {reg()} {rng.choice((0, 0, 0, rng.randrange(8)))}",
                f"{rng.choice(('ld', 'st'))} {reg()} {rng.choice(('A', 'B', 'S', '0'))} {rng.randrange(256)}", f"drive {pin()} {rng.choice('01Z')}",
                f"shift {pin()}{rng.choice(('', ' open'))}", f"{rng.choice(('sample', 'in'))} {pin()}", f"load8 {rng.randrange(256):08b}"][kind - 4] + n()

    labels = [f"l{i}" for i in range(lines // 5)]
    out = []
    for name in labels:
        out.append(name + ":")
        for _ in range(4):
            out.append(plain())
        there = rng.choice(labels)
        near = rng.randrange(1, 40)
        kind = rng.randrange(14)
        out += [[f"if {reg()} {rng.choice(('==', '!=', '<', '>=', '&'))} {x()} {there}"], [f"goto {there}"], [f"branch {rng.choice('01')} {there}"],
                [f"call {there} {rng.randrange(256):08b}"] if rng.random() < 0.3 else ["ret 0"], [f"ret {rng.choice('01')}"],
                ["now A", f"add A {near}", f"waitt {pin()} {rng.choice('01')} A {there}"], [f"wait {pin()} {rng.choice('01')}" + n()], [f"change {pin()}" + n()],
                ["now B", f"add B {near}", "until B"], ["now S", f"add S {near}", f"samplet {pin()} S{rng.choice(('', ' 0', ' 1'))}" + n()],
                ["now A", f"add A {near}", f"drivet {pin()} {rng.choice('01Z')} A"], [f"sleep {rng.randrange(1, 60)}"],
                [f"loop {3} {rng.randrange(1, 6)}", plain(), plain(), plain()],
                [f"host {rng.choice(('byte', 'start', 'error', 'mask'))} {rng.choice(('A', 'B', '7'))}{rng.choice(('', ' S', ' B'))}", "sleep 40"]][kind]
        if rng.random() < 0.06:
            out.append(f"take {reg()}")
    return "\n".join(out)


class AgainstTheChip(unittest.TestCase):
    def test_random_programs_match_on_every_clock(self):
        used, stopped, late, lost = set(), 0, 0, 0
        for seed in range(150):
            rng = random.Random(seed)
            program = []
            for _ in range(3):
                data = {a: rng.randrange(65536) for a in rng.sample(range(256), 12)}
                program.append((random_program(rng), rng.choice((1, 2, 4)), data))
            level, pads = [rng.randrange(2) for _ in PINS], []
            for _ in range(900):
                level = [v ^ (rng.random() < 0.04) for v in level]
                pads.append([int(v) for v in level])
            with self.subTest(seed=seed):
                m = compare(program, pads, idle={p: rng.choice("01Z") for p in PINS}, rng=rng, before=[random.Random(seed * 7 + i).randrange(2) for i in range(7)] if seed % 2 else None)
            used |= {op for c in m.contexts for op, _, _ in c.code}
            stopped += bool(m.faults)
            late += any(c.late for c in m.contexts)
            lost += m.full is not None
        self.assertLessEqual(set(Lanes.shape), used, "some instruction was never tried")
        self.assertGreater(min(stopped, late, lost), 5)

    def test_levels_from_before_the_start(self):
        """A pin that was low all along has not changed, and one that changes with the start has (I-055). The model has to be told, or it takes the first levels that it sees."""
        for first in (0, 1):
            for before in (None, 0, 1):
                text = "edge A p0\nhost byte A\nwait p0 0\nsleep 20\nedge A p0\nhost byte A"
                m = compare([text], [[first] + [1] * 6] * 20 + [[0] + [1] * 6] * 60, before=None if before is None else [before] + [1] * 6)
                changed = before is not None and before != first
                self.assertEqual([r[2] for r in m.host], [2 * changed, 22 if first else 2 * changed])

    def test_posts_and_puts_on_the_same_clock(self):
        read = "sleep 9\nget A 5\nhost byte A"
        for first, second in (("post", "post"), ("put", "post"), ("post", "put"), ("put", "put")):
            compare([f"set A 5\nsleep 4\n{first} A 5\n" + read, f"set A 48\nsleep 4\n{second} A 5\n" + read, read], [[1] * 7] * 60)

    def test_a_pin_that_moves_around_the_deadline(self):
        """The pin wins when it arrives on the last allowed clock. Random programs hit that clock too rarely."""
        for lanes in (1, 2, 4):
            for edge in range(28, 46):
                text = f"set A 35\nwaitt {PINS[0]} 1 A late\nhost byte 1\ngoto end\nlate: host byte 2\nend: now B\nhost byte B"
                compare([(text, lanes), "", ""], [[int(t >= edge)] + [1] * 6 for t in range(130)])

    def test_when_after_every_way_a_wait_can_end(self):
        """The pin is high already, or rises at some clock around the wait. `when` is asked at once and again much later."""
        p = PINS[0]
        for wait in (f"wait {p} 1", f"sample {p}\nchange {p}", f"waitt {p} 1 A end", f"samplet {p} A 1", f"samplet {p} B 1"):
            for lanes in (1, 4):
                for edge in (0, 20, 24, 25, 26, 27, 28, 30, 33, 60):
                    text = f"set A 34\nset B 3\nsleep 13\n{wait}\nwhen S\nhost byte S\nsleep 17\nwhen S\nend: host byte S"
                    compare([(text, lanes), "", ""], [[int(t >= edge)] + [1] * 6 for t in range(320)])

    def test_no_record_is_left_unread(self):
        """A wrong value that the host never reads would pass. So the comparison goes on until nothing is waiting, and says no more about the programs than before."""
        program, pads = [("set A 513\nhost mask A B\nset A 9", 4), ("host byte 7\nsleep 9\nhost byte 8", 1), ""], [[1] * 7] * 12
        trace, host, m = cosim.model(program, pads)
        self.assertGreater(sum(map(len, m.queues)), 3)
        longer, more, n = cosim.model(program, pads, drain=cosim.DRAIN)
        self.assertEqual((longer[:12], more[:12], any(n.queues), longer[-1][4]), (trace, host, False, 0))
        self.assertEqual([r[:4] for r in n.records], [r[:4] for r in m.records])
        for drain in (1, 2, 20):
            self.assertRaises(RuntimeError, cosim.model, program, pads, drain=drain)
        self.assertRaises(RuntimeError, cosim.model, ["", "", ""], pads[:1], says={0: (True, 0, 123)}, drain=2)          # cut off in the middle of a message
        self.assertEqual(len(cosim.model(["", "", ""], pads[:1], says={0: (True, 0, 123)}, drain=3)[0]), 4)
        self.assertEqual(len(cosim.model(["", "", ""], pads, drain=1)[0]), 13)
        self.assertEqual(len(cosim.model(["again: host byte 1\ngoto again", "", ""], pads[:6], drain=40)[0]), 46)           # a program that never stops sending
        told = cosim.model(["take A\nhost byte A", "", ""], pads, says={10: (True, 0, 0x1234)}, drain=cosim.DRAIN)        # the test ends in the middle of a message from the host
        self.assertEqual(told[1][10:13], [0x100, 0x134, 0x112])

    def test_a_wrong_record_on_the_last_clock(self):
        """Found by Codex Desktop. Three chips with a mistake in the records: a value that is wrong, a record too many and one that never comes. Also at the end of the longest tests, and in a bench built for more."""
        text = (ROOT / "chip/rtl/tt_lanes.sv").read_text()
        keep = "records[tail] <= {record_wide, record_kind, record_lane, clock, record_high, record_low};"
        wire = "wire keep = record && !used[2];"
        self.assertEqual((text.count(keep), text.count(wire)), (1, 1))
        with tempfile.TemporaryDirectory() as d:
            for name, old, new in (("right", "", ""), ("wrong", keep, keep.replace("record_low}", "record_low ^ 16'd1}")), ("extra", wire, "wire keep = (record || clock == 16'd65533 && g == 1) && !used[2];"), ("missing", wire, "wire keep = record && !used[2] && clock != 16'd65535;")):
                file = Path(d, name + ".sv")
                file.write_text(text.replace(old, new) if old else text)
                for clocks, room in ((65536, False), (65537, True)):
                    exe = cosim.build(rtl=[file, ROOT / "chip/rtl/lane_group.sv"], flags=(f"-Pbench.ROOM={clocks + cosim.DRAIN}",) if room else ())
                    run = lambda: compare(["loop 1 16\nsleep 4095\nsleep 10\nhost byte 23", "", ""], [[1] * 7] * clocks, exe=exe, room=room)
                    with self.subTest(name, clocks=clocks):
                        if name == "right":
                            self.assertEqual([(r[0], r[3]) for r in run().records], [(65535, 23)])
                        else:
                            self.assertRaises(AssertionError, run)
        self.assertRaises(ValueError, compare, ["", "", ""], [[1] * 7] * 65537)

    def test_lanes_that_drive_one_pin_on_the_same_clock(self):
        """The lowest lane of the lowest group wins. B holds the lane number."""
        for lanes in (2, 4):
            for low in ("01", "10", "Z1", "1Z"):
                text = f"set A 30\nif B != 0 high\ndrivet {PINS[3]} {low[0]} A\ngoto end\nhigh: drivet {PINS[3]} {low[1]} A\nend: sleep 20"
                m = compare([(text, lanes), (text, lanes), ""], [[1] * 7] * 50)
                self.assertFalse(m.faults)

    def test_loads_and_stores_in_the_memory_that_holds_the_program(self):
        rng = random.Random(5)
        for lanes in (1, 2, 4):
            # every lane stores values of its own into its own words and into words of its neighbours, both halves, then reads them back. B stays the lane number
            text = "".join(f"set A {rng.randrange(65536)}\nadd A B\nst A B {rng.choice((0, 1, 2, 3, 252, 253, 254, 255))}\nld S B {rng.choice((0, 1, 2, 254, 255))}\n"
                           f"post S {i % 8}\nsub S B\nst S 0 {rng.randrange(256)}\nld A B {rng.randrange(256)}\nhost mask A S\n" for i in range(12))
            data = {a: rng.randrange(65536) for a in range(256)}
            m = compare([(text, lanes, data)] * 3, [[1] * 7] * 1500)
            self.assertFalse(m.faults)
            self.assertGreater(len(m.records), 20)

    def test_the_largest_programs_fit(self):
        rng = random.Random(6)
        data = {a: rng.randrange(65536) for a in (0, 1, 254, 255)}
        full = "add S 1\n" * 120 + "ld A 0 255\nld B 0 254\nhost mask A B\nld A 0 1\nld B 0 0\nhost mask A B\nhost byte S"
        m = compare([(full, 1, data), "add S 1\n" * 254 + "host byte S", (full, 4, data)], [[1] * 7] * 900)
        self.assertEqual([r[3] for r in m.records if r[1] < 2], [data[255] << 0 | data[254] << 16, data[1] | data[0] << 16, 120, 254])
        for bad in ((full + "\nsleep 1", 1, data), "add S 1\n" * 256, ("sleep 1", 1, {256: 0}), ("sleep 1", 1, {0: 65536}), ("sleep 1", 1, {-1: 0})):
            for build in (lambda p: image(PINS, p), lambda p: Lanes(PINS, most=4, together=True).load(p)):
                with self.assertRaises(Fault):      # I-029 and I-030, found by Codex Desktop
                    build([bad])

    def test_comparisons_at_their_edges(self):
        for x in (0, 1, 4094, 4095, 32767, 32768, 65534, 65535):
            for y in (0, 1, 4095):
                text = "".join(f"if A {op} {y} l{i}\nadd S {1 << i}\nl{i}: " for i, op in enumerate(("<", ">=", "==", "!="))) + "host byte S"
                compare([f"set A {x}\nset S 0\n{text}", f"set A {x}\nset B {y}\nset S 0\n{text}".replace(f" {y} l", " B l"), ""], [[1] * 7] * 60)

    def test_the_host_writes_a_register_that_is_in_use(self):
        """A value from the host replaces the old one, and on the same clock it is combined with what lanes put or post."""
        for op in ("put", "post", "sleep 1 ;"):
            for clock in range(18, 26):     # the message takes three clocks, and the lane acts on clock 22
                m = compare([f"set A 3855\nput A 5\nset A 48\nsleep 15\n{op} A 5\nsleep 9\nget A 5\nhost byte A"], [[1] * 7] * 70, says={clock: (False, 5, 0xC000)})
                self.assertTrue(m.records[0][3] & 0xC000 or op == "put")

    def test_a_lane_that_fails_leaves_its_neighbours_alone(self):
        """One lane stops for a call inside a call, at any moment, while the others store, load, wait and report."""
        rng = random.Random(31)
        for lanes in (2, 4):
            for n in range(24):
                bad = rng.randrange(lanes)
                work = "".join(rng.choice((f"st A B {rng.randrange(0, 250)}\n", f"ld S B {rng.randrange(0, 250)}\n", "add A 77\n", f"sleep {rng.randrange(1, 9)}\n", "drive p1 1\ndrive p1 0\n", "host mask A S\n"))
                               for _ in range(30))
                text = f"if B != {bad} good\nsleep {rng.randrange(1, 120)}\nf: call f 00000000\ngood: {work}host mask A S"
                m = compare([(text, lanes, {a: rng.randrange(65536) for a in range(256)}), "sleep 99\nhost byte 1", ""], [[1] * 7] * 500)
                self.assertEqual({k for _, k, _ in m.faults}, {bad})

    def test_the_longest_waits_and_loops(self):
        """Found by chip/quality/coverage.py: no test slept longer than 2,047 clocks."""
        for lanes in (1, 2, 4):
            for clocks in (2047, 2048, 2049, 4095, 4096):
                m = compare([(f"drive p1 1\nsleep {clocks}\ndrive p1 0 @64\nhost byte A", lanes), "", ""], [[1] * 7] * 4250)
                self.assertEqual((len(m.records), m.full), (lanes, None))
                self.assertGreater(m.records[0][0], clocks + 64)
        for length in (1, 2, 15):
            m = compare([f"loop {length} 256\n" + "add A 1\n" * length + "host byte A", "", ""], [[1] * 7] * 4250)
            self.assertEqual(m.records[0][3], 256 * length)

    def test_a_record_that_arrives_as_the_full_queue_empties(self):
        """The manual says that it is still lost on that very clock, and kept one clock later."""
        lost, kept = 0, 0
        for pace in (1, 2, 3):
            for wait in range(1, 14):
                for kind in ("byte A", "mask A B"):
                    m = compare(["\n".join([f"host {kind}"] * 4 + [f"sleep {wait}", f"host {kind}"]), "", ""], [[1] * 7] * 150, pace=pace)
                    pops = {r[4] for r in m.records}
                    lost += m.full is not None and m.full in pops
                    kept += m.full is None and len(m.records) == 5 and m.records[4][0] - 1 in pops
        self.assertGreater(min(lost, kept), 3, "the sweep has to hit both clocks")

    def test_every_group_can_be_read_at_the_pins(self):
        """I-024, found by Codex Desktop: the first version could not read the last two of six groups."""
        for groups, lanes in ((6, 1), (3, 4), (3, 1)):
            m = compare([f"host byte {20 + g}\nhost mask A B\nsleep 30\nhost byte {40 + g}" for g in range(groups)], [[1] * 7] * 260, groups, lanes)
            self.assertEqual((len(m.records), all(r[4] for r in m.records)), (3 * groups, True))

    def test_the_three_jobs_run_the_same_on_the_chip(self):
        for job, program, cpb in (("i2c", i2c.lanes, 150), ("i2c", i2c.lanes, 22), ("uart", uart.lanes, 521), ("uart", uart.lanes, 56), ("usb", usb.lanes, 40), ("usb", usb.lanes, 14)):
            for case in sample(job, cpb):              # I2C: 94 with every kind of interruption (I-065). UART and USB: all, since every ninth left out every conversation made for a limit
                with self.subTest(job=job, cpb=cpb, case=case.name):
                    replay(case, program(cpb))


if __name__ == "__main__":
    unittest.main()
