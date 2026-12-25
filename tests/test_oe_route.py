"""Regression tests for the registered G3 post-route evidence."""
from copy import deepcopy
from unittest import TestCase

from physical import oe_review as review
from v2.report import read


class RegisteredRoute(TestCase):
    def test_evidence_is_one_complete_physical_run(self):
        data = read("oe-route")
        review.validate(data)
        faults = {
            "antenna": ("metrics", "route__antenna_violation__count", 1),
            "missing paths": ("path_reports", "nom_fast_1p32V_m40C", "hold", "paths", 999),
            "hold headroom": ("path_reports", "nom_fast_1p32V_m40C", "hold", "below_50ps", 0),
            "disconnected pins": ("metrics", "design__disconnected_pin__count", 50),
            "missing supply": ("chain", "power", "connected", 87),
            "changed mask": ("chain", "power", "without_dates", "gds", "a"*64),
            "wrong post-fill netlist": ("chain", "power", "pnl_sha256", 2, "b"*64),
            "lost control": ("chain", "power", "missing_before", 0),
            "unpowered input": ("chain", "databases", "powered", data["chain"]["databases"]["repair"]),
            "hold": ("metrics", "timing__hold__ws__corner:nom_fast_1p32V_m40C", -0.001),
            "netlist": ("firmware", "netlist_sha256", "b"*64),
            "proof": ("proof", "guard_equivalence", False),
            "old control": ("control", "cold", "unknown_first", 0),
            "first edge": ("cold", "rows", 0, "first", "000x000x"),
            "missing diode": ("chain", "delta", "diodes", 0, "ANTENNA_99"),
            "altered placement": ("chain", "databases", "detour", "1"*64),
            "lost endpoint": ("connectivity", "terminals", 117037),
            "precheck": ("route", "prechecks", 9),
            "config": ("config_sha256", "config_merged.json", "a"*64),
            "gate sequence": ("gates", "frames", 567),
            "missing protocol packet": ("firmware", "packets", 511),
            "premature silicon claim": ("silicon_signoff", True),
        }
        for key, mutation in faults.items():
            bad = deepcopy(data)
            node = bad
            for part in mutation[:-2]:
                node = node[part]
            node[mutation[-2]] = mutation[-1]
            with self.subTest(key=key), self.assertRaises(ValueError):
                review.validate(bad)

    def test_extracted_load_envelope_and_stress_controls(self):
        rows = read("oe-route")["loads"]["rows"]
        light = [r for r in rows if max(r["data_ff"], r["enable_ff"]) <= 48]
        self.assertEqual(len(light), 39)
        self.assertTrue(all(review.loads.passes(r, 500) for r in light))
        stress = [r for r in rows if r["data_ff"] == 192]
        self.assertTrue(all(review.loads.passes(r, 250) for r in stress))
        self.assertEqual([r["corner"] for r in stress if not review.loads.passes(r, 350)],
                         ["fast_1p32V_m40C"])
        heavy = [r for r in rows if r["data_ff"] == 384]
        self.assertEqual(sum(r["violations"] for r in heavy), 7)
        self.assertTrue(all(not review.loads.passes(r) for r in heavy))

    def test_load_limits_even_if_the_summary_is_recomputed(self):
        for fault in ("light", "heavy"):
            bad = read("oe-route")
            report = bad["loads"]
            rows = report["rows"]
            if fault == "light":
                rows[0]["violations"] = 1
            else:
                for row in rows:
                    if row["data_ff"] == 384:
                        safe = next(r for r in rows if r["data_ff"] == r["enable_ff"] == 6
                                    and r["corner"] == row["corner"])
                        for k in ("arrivals_ns", "hold_ns", "setup_ns", "violations"):
                            row[k] = safe[k]
            report["summary"] = review.loads.summary(rows)
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                review.validate(bad)

    def test_timing_and_load_failures_are_visible(self):
        data = read("oe-route")
        for key in ("clock", "early", "pulse", "setup", "sdf", "corner", "grid", "nominal",
                    "driver", "tie", "unrelated", "load", "late"):
            bad = deepcopy(data)
            wave = bad["waveforms"]
            loads = bad["loads"]
            pin = bad["windows"]["corners"]["fast_1p32V_m40C"]["pins"][0]
            if key == "clock":
                pin["launch"]["on"] = pin["launch"]["early"]
            elif key == "early":
                wave["rows"][-1]["minimum_gap_ps"] = 0
            elif key == "pulse":
                wave["rows"][-1]["events"] += 2
            elif key == "setup":
                loads["rows"][4]["setup_ns"] += 0.1
            elif key == "sdf":
                wave["rows"][0]["sdf_sha256"] = wave["rows"][-1]["sdf_sha256"]
            elif key == "corner":
                wave["rows"].pop()
            elif key == "grid":
                loads["rows"].pop()
            elif key == "nominal":
                loads["rows"][4]["arrivals_ns"][0][1] += 0.001
            elif key == "driver":
                wave["paths"]["uio_oe[1]"].append("mux2_1")
            elif key == "tie":
                bad["arrivals_ps"][0]["uio_oe[1]"][0] = max(bad["arrivals_ps"][0]["uio_out[1]"])
            elif key == "unrelated":
                loads["spef_sha256"] = "a"*64
            elif key == "load":
                loads["summary"][-1]["violations"] += 1
            elif key == "late":
                pin["arrivals_ns"]["late"] = pin["arrivals_ns"]["on"]
                pin.update(review.pw.margins(pin["arrivals_ns"]))
            with self.subTest(key=key), self.assertRaises(ValueError):
                review.validate(bad)

    def test_raw_timing_paths_must_support_the_summary(self):
        sample = ("\nStartpoint: r0 (flip-flop)\nEndpoint: r1 (flip-flop)\nPath Type: min\n"
                  "  0.036197   slack (MET)\n")
        text = sample.replace("0.036197", "0.050000") + sample
        summary = review.path_summary(text, "min", 0.03619715, 2)
        self.assertEqual((summary["below_50ps"], summary["below_100ps"]), (1, 2))
        for bad in (sample, text.replace("min", "max", 1), text.replace("MET", "VIOLATED"),
                    text.replace("0.036197", "0.036198"), text.replace("0.050000", "-0.01")):
            with self.assertRaises(ValueError):
                review.path_summary(bad, "min", 0.03619715, 2)
