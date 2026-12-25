"""The order in which a slow host gets records from two groups (I-069), on the model and on the Verilog. Found by Codex Desktop with the Verilog of S13 (astra/v2-response)."""

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from arch.firmware import i2c
from arch.lanes import KINDS, Lanes
from chip import host
from evals.threeway import capture, cases


class Slow(Lanes):
    """A host that takes one byte every `pace` clocks and keeps what it gets"""
    pace = 4

    def load(self, program):
        self.got = []
        drives = super().load(program)
        self.manual = True
        return drives

    def tick(self):
        if self.cycle % self.pace == 0:
            self.got.append(self.read())
        super().tick()


def arrived(stream):
    """host.records, for a stream in which the chip also said "nothing waits" between records"""
    out, i = [], 0
    while i < len(stream):
        if not stream[i]:
            i += 1
            continue
        size = 7 if stream[i] & 0x80 else 5
        out += host.records(stream[i:i + size])
        i += size
    return out


def talk(pace, name="write-2", speed=22):
    case = next(c for c in cases("i2c", speed, 91, 4) if c.name == name)
    chip = Slow(tuple(case.wires), most=4, together=True)
    chip.pace = pace
    capture(case, chip, i2c.lanes(speed))
    for _ in range(20000):
        if all(r[4] is not None for r in chip.records):
            break
        chip.step(1)
    made = [(KINDS.index(kind) + 1, clock & 0xFFFF, value) for clock, _, kind, value, _ in chip.records]
    return chip, made, [(r[0], r[3], r[4][0]) for r in arrived(chip.got)], arrived(chip.got)


class Order(unittest.TestCase):
    def test_a_fast_host_gets_them_in_order(self):
        chip, made, got, _ = talk(4)
        self.assertIsNone(chip.full)
        self.assertEqual(got, made)

    def test_a_slow_host_gets_the_stop_before_bytes_and_sorting_restores_the_order(self):
        chip, made, got, records = talk(128)
        self.assertIsNone(chip.full, "nothing is lost")
        self.assertEqual(sorted(got), sorted(made))
        self.assertNotEqual(got, made, "if this chip hands records out in order, the manual and host.in_order can say so")
        stop = KINDS.index("stop") + 1
        self.assertLess([r[0] for r in got].index(stop), len(got) - 1, "the STOP came before something made earlier")
        self.assertEqual([(r[0], r[3], r[4][0]) for r in host.in_order(records)], made)
        groups = {r[1] for r in records}
        self.assertGreater(len(groups), 1)
        for g in groups:                                    # each group by itself comes in order
            self.assertEqual([r[3] for r in records if r[1] == g], sorted(r[3] for r in records if r[1] == g))

    def test_the_verilog_does_the_same(self):
        """The pin levels that the model saw go to the Verilog, with a host that reads a byte every 128 clocks and then empties the queues. cosim.compare stops at
        the first clock on which pins, marks or the byte read differ, so the Verilog hands out the STOP before the last byte too."""
        from chip import cosim
        case = next(c for c in cases("i2c", 22, 91, 4) if c.name == "write-2")
        names, seen = tuple(case.wires), []

        class Recorder(Lanes):
            def drive(self, pins):
                seen.append([int(pins[p]) for p in names] + [1] * (len(cosim.PINS) - len(names)))
                super().drive(pins)

        capture(case, Recorder(names, most=4, together=True), i2c.lanes(22))
        program = cosim.rename(i2c.lanes(22), names)
        trace, _, m = cosim.model(program, seen, pace=128, drain=cosim.DRAIN)
        self.assertIsNone(m.full)
        got = [(r[0], r[4][0]) for r in arrived([row[4] for row in trace if row[4] is not None])]
        byte, start, stop = (KINDS.index(k) + 1 for k in ("byte", "start", "stop"))
        self.assertEqual(got, [(start, 0), (byte, 82), (stop, 0), (byte, 205)])
        cosim.compare(program, seen, pace=128)

    def test_sorting_across_the_end_of_the_clock(self):
        records = [(1, 1, 0, 3, (7,)), (1, 0, 0, 65530, (1,)), (1, 0, 0, 65535, (2,)), (1, 0, 0, 5, (3,))]
        self.assertEqual([r[3] for r in host.in_order(records)], [65530, 65535, 3, 5])
        self.assertEqual(host.in_order([]), [])
        same = [(1, 0, 0, 9, (1,)), (2, 1, 0, 9, (2,))]
        self.assertEqual(host.in_order(same), same)

    def test_sorting_does_not_claim_more_than_it_can(self):
        """two records half a turn of the clock apart or more come out in the wrong order: the manual says so"""
        records = [(1, 0, 0, 100, (1,)), (1, 1, 0, 100 + 40000, (2,))]
        self.assertEqual([r[3] for r in host.in_order(records)], [40100, 100])

    def test_the_last_span_that_sorts_and_the_first_that_does_not(self):
        """32,767 clocks from the earliest to the latest record still sort, whichever arrives first and wherever the clock begins again.
        At exactly 32,768 the order is no longer guaranteed: one order of arrival comes out wrong (Codex Desktop's example, M-0570), and
        the other happens to come out right (M-0586)."""
        for begin in (0, 100, 32767, 32768, 32769, 65535):
            early, late = (1, 0, 0, begin, (1,)), (1, 1, 0, (begin + 32767) & 0xFFFF, (2,))
            middle = (1, 2, 0, (begin + 16000) & 0xFFFF, (3,))
            for arrival in ([early, late], [late, early], [middle, late, early], [late, middle, early], [early, middle, late]):
                with self.subTest(begin=begin, arrival=[r[3] for r in arrival]):
                    self.assertEqual(host.in_order(arrival), sorted(arrival, key=lambda r: (r[3] - begin) & 0xFFFF))
        self.assertEqual([r[3] for r in host.in_order([(1, 0, 0, 100, (1,)), (1, 1, 0, 32868, (2,))])], [32868, 100])
        self.assertEqual([r[3] for r in host.in_order([(1, 1, 0, 32868, (2,)), (1, 0, 0, 100, (1,))])], [100, 32868])


if __name__ == "__main__":
    unittest.main()
