"""Live cross-design tests plus evidence checks for START/STOP and the peer contract."""
from copy import deepcopy
from dataclasses import replace
from itertools import product
from unittest import TestCase

from experiments import io_sweep, registered_oe as oe
from physical import startup
from v2 import io_regression as regression
from v2.builder import Frame, example
from v2.report import read
from v2.tool import timing


class IORegression(TestCase):
    def test_all_pin_traces(self):
        # Actually rerun both RTL designs, including the deliberately
        # too-fast clock, byte cuts and every in-flight interruption.
        self.assertEqual(regression.run(), read("registered-oe")["regressions"])

    def test_mixed_dispatch_at_every_lane_phase(self):
        # Same low bits, opposite routes. Stay on one image for the whole
        # sweep so a late firmware reply cannot hide behind a reset.
        p = example("mixed", lanes=4, earliest_capture=12)
        self.assertEqual(timing(p, 12)["return_setup"], 2)
        with self.assertRaises(ValueError):
            example("mixed", lanes=4, earliest_capture=4)
        wire = regression.Wire(p)
        for low, phase in product(range(128), range(4)):
            wire.send(low, low ^ 0xa5, 12, phase=phase, period=12)
            table_byte = (73 * (low & 15) + 41) & 255
            wire.send(0x80 | low, table_byte, 12, phase=phase, period=12)
        trace, = regression.transactions([wire])
        latency = wire.judge(*trace)
        self.assertEqual(latency[::2], [3] * 512)
        for i in range(128):
            self.assertCountEqual(latency[8*i+1:8*i+8:2], [7, 8, 9, 10])

    def test_one_bit_filter_still_needs_two_samples(self):
        for rx, filtered in product(range(1, 17), (True, False)):
            p = example("echo", frame=Frame(rx_bits=rx, tx_bits=1, glitch_filter=filtered))
            if filtered:
                with self.assertRaisesRegex(ValueError, "two samples"):
                    timing(p, 2)
            else:
                self.assertIsNone(timing(p, 2)["following_setup"])
            self.assertEqual(timing(p, 4)["return_setup"], 1)

    def test_start_conflict_is_rejected_for_every_reply_pin(self):
        for pin, bit, drain in product(range(7), range(2), (False, True)):
            f = Frame(pins=tuple((pin+n) % 7 for n in (4, 5, 6, 0)), open_drain=drain)
            p = example("echo", frame=f)
            image = bytearray(p.image)
            image[3] = bit << pin
            image[4] = 1 << ((pin+1) % 7)
            self.assertEqual(timing(replace(p, image=bytes(image)), 8)["return_setup"], 1)
            image[4] |= 1 << pin
            with self.assertRaisesRegex(ValueError, "disabled at START"):
                timing(replace(p, image=bytes(image)), 8)
            # A stale Frame must not allow a conflicting encoded pin to slip through.
            image[10] ^= 2
            with self.assertRaisesRegex(ValueError, "framing"):
                timing(replace(p, image=bytes(image)), 8)

    def test_replay_reports_only_active_intervals(self):
        case = [dict(pin=2)]
        self.assertEqual(startup.pulses(case, [[(100, 0, 0), (110, 0, 4),
                                                (130, 4, 4), (155, 4, 0)]]), [[0, 110, 155]])
        self.assertEqual(startup.pulses(case, [[]]), [])
        for bad in ([], [[(100, 0, 1)]], [[(100, 0, 4)]], [[(120, 0, 4), (119, 0, 0)]]):
            with self.assertRaises(ValueError):
                startup.pulses(case, bad)

    def test_preserve_routed_counterexample(self):
        data = read("startup")
        startup.validate(data)
        s = data["summary"]
        self.assertEqual((s["replays"], s["pulses"], s["peak_ps"]), (1008, 152, 1042))
        self.assertEqual((s["pins"], s["modes"]), ([2, 3, 4, 5, 6], ["start"]))
        _, cases = startup.vectors()
        for row in data["rows"]:
            for i, _, _ in row["pulses"]:
                self.assertTrue(cases[i]["preload"])
                self.assertEqual(cases[i]["mode"], "start")
        for mutation in ("wrong_port", "missing_column", "different_net", "lost_bug"):
            bad = deepcopy(data)
            if mutation == "wrong_port":
                bad["rows"][0]["pulses"][0][0] = 0
            elif mutation == "missing_column":
                bad["rows"].pop()
            elif mutation == "different_net":
                bad["netlist_sha256"] = "0"*64
            else:
                for row in bad["rows"]:
                    row["pulses"] = []
                bad["summary"] = startup.summary(bad["rows"], cases)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                startup.validate(bad)

    def test_electrical_control_and_minimum_cost(self):
        data = read("registered-oe")
        oe.validate(data)
        trial = data["sweep"]
        self.assertEqual(trial["selected"], "oe-2")
        scores = trial["scores"]
        self.assertEqual(scores[oe.NAME]["violations"], 32)
        self.assertEqual(scores["oe-0"]["violations"], 0)
        self.assertLess(scores["oe-1"]["turn_on_ns"], .350)
        self.assertGreater(scores["oe-2"]["turn_on_ns"], .350)
        self.assertLess(scores["oe-2"]["hold_ns"], 0)
        failed = {k: dict(v, eligible_for_layout=False) for k, v in scores.items()}
        self.assertIsNone(io_sweep.select(failed))
        for mutation in ("gate", "startup", "coverage", "induction", "stale", "terminals",
                         "direct", "hold", "winner", "routed"):
            bad = deepcopy(data)
            sweep = bad["sweep"]
            if mutation == "gate":
                bad["buffered_gates"]["netlist_sha256"] = bad["netlist_sha256"]
            elif mutation == "startup":
                bad["gate_handoffs"]["cases"] -= 1
            elif mutation == "coverage":
                bad["regressions"]["interrupts"][0]["pending"] = 0
            elif mutation == "induction":
                bad["proof"]["clear_fault_rejected"] = False
            elif mutation == "stale":
                sweep["windows"]["oe-1"]["corners"].popitem()
            elif mutation == "terminals":
                sweep["connectivity"]["oe-2"]["terminals"] -= 1
            elif mutation == "direct":
                bad["direct_q"]["uio_oe"][0] = bad["direct_q"]["uio_out"][0]
            elif mutation == "hold":
                sweep["scores"]["oe-2"]["hold_ns"] = 1
            elif mutation == "winner":
                sweep["selected"] = "oe-3"
            else:
                bad["routed"] = True
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                oe.validate(bad)

    def test_candidate_application_replay_is_complete(self):
        from experiments import oe_apps
        data = read("oe-applications")
        oe_apps.validate(data)
        self.assertEqual(data["inputs"]["rtl_sha256"], read("registered-oe")["rtl_sha256"])
        for mutation in ("clocks", "inputs", "reads", "ambiguous", "required", "controls", "partial"):
            bad = deepcopy(data)
            result = bad["result"]
            if mutation == "clocks":
                result["checked_clocks"] -= 1
            elif mutation == "inputs":
                bad["vectors_sha256"] = "0" * 64
            elif mutation == "reads":
                result["checked_reads"] -= 1
            elif mutation == "ambiguous":
                result["counts"]["ambiguous"] = {"pass": 7}
            elif mutation == "required":
                result["counts"]["required"]["pass"] -= 1
            elif mutation == "controls":
                result["rejected_controls"].pop()
            else:
                bad["complete"] = False
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                oe_apps.validate(bad)

    def test_stale_timing_settings_lose_the_reply(self):
        # Corrupt one byte after compilation, keeping the Python timing
        # description and all other bytes intact. Then bypass admission
        # deliberately to verify that the pin-level failure is real.
        direct = example("echo")
        firmware = example("mixed", lanes=1, earliest_capture=7)
        for field, p, index, value, period, expected, fault in (
            ("watchdog", direct, 24, 5, 16, 0x81, 0x23),
            ("budget", firmware, 12, 0, 12, 114, 0x4b),
            ("lane schedule", firmware, 5, 3, 12, 114, 0x4b),
        ):
            with self.subTest(field=field):
                timing(p, period)
                raw = bytearray(p.image)
                raw[index] = value
                bad = replace(p, image=bytes(raw))
                with self.assertRaisesRegex(ValueError, "timing settings"):
                    timing(bad, period)
                good_wire, bad_wire = regression.Wire(p), regression.Wire(bad)
                for wire in (good_wire, bad_wire):
                    wire.send(0x81, expected, p.earliest_capture, period=period)
                good, damaged = regression.transactions([good_wire, bad_wire])
                self.assertEqual(good_wire.judge(*good), [p.worst_clocks])
                self.assertEqual(damaged[1][bad_wire.transactions[0].end], fault)
                with self.assertRaisesRegex(ValueError, "output never enabled"):
                    bad_wire.judge(*damaged)
