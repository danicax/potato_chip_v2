"""Regression checks for the SRAM placement and fixed-netlist clock sweeps."""
from copy import deepcopy
from unittest import TestCase

from physical import margins, sram_clock as clock, sram_trials as trials
from v2.report import read


class ClockSweep(TestCase):
    def test_clock_limits(self):
        data = read("sram-clock-10")
        timing = read("joint-final")["stress"]
        clock.validate(data, timing)
        self.assertEqual(clock.constraints(48), clock.REFERENCE.read_text())
        self.assertEqual([clock.worst(data, rate)["violations"] for rate in clock.MHZ],
                         [0, 9, 35, 57, 88, 132, 165, 438, 933])
        for field in ("inputs", "runs", "sdc", "count", "slack", "endpoint"):
            bad = deepcopy(data)
            row = bad["runs"]["slow_1p08V_125C_49"]
            if field == "inputs":
                bad["inputs"]["SPEF"] = "0"*64
            elif field == "runs":
                bad["runs"].pop("fast_1p32V_m40C_60")
            elif field == "sdc":
                row["sdc"] = bad["runs"]["slow_1p08V_125C_48"]["sdc"]
            elif field == "count":
                row["setup"]["violations"] = 0
            elif field == "slack":
                row["setup"]["worst_ns"] -= .01
            else:
                row["endpoint_sha256"] = "0"*64
            with self.subTest(field=field), self.assertRaises(ValueError):
                clock.validate(bad, timing)

    def test_malformed_output(self):
        for output in ("", "@@POINT 0 500 250\n@@EDGE hold\n@@DONE\n", "@@DONE\n"):
            with self.subTest(output=output), self.assertRaises(ValueError):
                clock.parse(output)
        with self.assertRaises(ValueError):
            clock.constraints(61)


class PlacementSweep(TestCase):
    def test_coverage(self):
        data = read("sram-trials")
        trials.validate(data)
        self.assertCountEqual([r["bit"] for r in data["monitored"]], [20]*35 + [24]*12)
        self.assertEqual([len(r["moves"]) for r in data["trials"]], [5, 5, 10])
        for field in ("move", "wire", "source", "path", "select", "netlist", "stress"):
            bad = deepcopy(data)
            trial = bad["trials"][0]
            if field == "move":
                trial["moves"].popitem()
            elif field == "wire":
                trial["cap_ff"]["down"] = bad["cap_ff"]["down"]
            elif field == "source":
                bad["monitored"][0]["bit"] ^= 4
            elif field == "path":
                trial["paths"].pop()
            elif field == "select":
                bad["repair_seed"] = "invalid"
            elif field == "netlist":
                trial["powered"] = "0"*64
            else:
                trial["stress"]["runs"].popitem()
            with self.subTest(field=field), self.assertRaises(ValueError):
                trials.validate(bad)

    def test_repair_seed_cannot_bypass_timing(self):
        base = read("joint-final")["stress"]
        row = read("sram-trials")["trials"][0]
        # The first trial improves setup, but loses a fraction of a ps at
        # the stress point. It can seed another experiment only.
        self.assertEqual(trials.selection([row], base), dict(selected=None, repair_seed="down"))
        for condition in ("hold", "stress", "more_failures", "electrical", "setup"):
            bad = deepcopy(row)
            stress = bad["stress"]
            if condition == "hold":
                margins.point(stress, "fast", 250)["hold"]["worst_ns"] -= .001
            elif condition == "stress":
                margins.point(stress, "fast", 300, 750)["hold"]["worst_ns"] -= .001
            elif condition == "more_failures":
                margins.point(stress, "fast", 300, 750)["hold"]["violations"] += 1
            elif condition == "electrical":
                next(iter(bad["timing"].values()))["violations"] = 1
            else:
                margins.point(stress, "slow", 300, 750)["setup"]["worst_ns"] = 0
            with self.subTest(condition=condition):
                self.assertEqual(trials.selection([bad], base), dict(selected=None, repair_seed=None))
