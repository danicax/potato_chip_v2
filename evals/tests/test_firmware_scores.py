"""Keep the firmware comparison tied to the original public pin tests."""
import json
from pathlib import Path
import unittest

from evals.lab import cases
from evals.lab.compare import compare, verified
from evals.lab.flags import explicit_flags

LAB = Path(__file__).resolve().parents[1] / "lab"
ARCHIVE = LAB / "evidence"


def read(name):
    return json.loads((ARCHIVE / (name + ".json")).read_text())


class FirmwareScores(unittest.TestCase):
    def test_archived_comparison(self):
        base = json.loads((LAB / "baseline.json").read_text())
        one, two = read("peripherals"), read("combined")
        pool = list(cases())
        for report, design in ((one, "evals.lab.applications"), (two, "evals.lab.parallel")):
            self.assertEqual(report["design"], design)
            self.assertEqual(report["level"], "RTL replay")
            self.assertFalse(report["dirty"])
        first = compare(base, one, pool)
        second = compare(one, two, pool)
        self.assertEqual([len(x) for x in first], [0, 91, 7])
        self.assertEqual([len(x) for x in second], [0, 62, 0])
        self.assertEqual(sum(e["status"] == "pass" for e in two["cases"]), 313)
        self.assertFalse(any(e["status"] == "not run" for e in two["cases"]))
        flags = read("flags")
        self.assertEqual(flags["level"], two["level"])
        self.assertEqual(flags["design"], two["design"])
        results = verified(flags, list(explicit_flags()))
        self.assertEqual(results, dict.fromkeys(first[2], "pass"))
        self.assertEqual(set(results), {e["case"] for e in two["cases"] if e["status"] == "fail"})

    def test_cold_start_is_separate(self):
        trials = read("cold")
        self.assertEqual([t["period"] for t in trials], list(range(36, 45)))
        for t in trials:
            self.assertEqual(t["level"], "RTL replay")
            if 38 <= t["period"] <= 42:
                self.assertEqual(t["records"], 256)
                self.assertIsNone(t["firstFailure"])
            else:
                self.assertEqual(t["firstFailure"], "host-missing" if t["period"] < 38 else "host-time")

    def test_routed_replay_preserves_the_verdicts(self):
        report = read("gates")
        reference = json.loads((LAB.parents[1] / "review/evidence/S10D/full48.json").read_text())
        self.assertTrue(report["complete"] and report["twoState"] and report["truncationRejected"])
        self.assertFalse(report["delayAnnotation"])
        for name in ("netlist", "library", "memory", "driver"):
            self.assertEqual(report[name], reference[name])
        self.assertEqual(set(report["controls"]), {"drive", "host", "enable"})
        self.assertEqual((report["clocks"], report["reads"]), (9159641, 2234284))
        self.assertEqual(report["resets"], 3 * 327)
        self.assertEqual(report["clocks"], sum(s["clocks"] for s in report["suites"].values()))
        for key in ("combined", "flags"):
            rtl = read(key)
            suite = report["suites"][key]
            self.assertEqual(suite["workload"], rtl["workload"])
            self.assertEqual(suite["cases"], len(rtl["cases"]))
            self.assertEqual(suite["passed"], sum(e["status"] == "pass" for e in rtl["cases"]))

    def test_memory_limit_and_peer_stress(self):
        cap = read("capacity")
        self.assertEqual(cap["level"], "RTL replay")
        self.assertEqual((cap["samples"], cap["reads"], cap["nacks"]), (250, 254, 11))
        self.assertTrue(cap["overflowRejected"])
        self.assertEqual(cap["counterWraps"], cap["padClocks"] // 65536)
        trials = read("bridge-peer")
        self.assertEqual([r["delay"] for r in trials[:16]], list(range(16)))
        self.assertEqual([r["wrongReplies"] for r in trials[:16]], [0]*12 + [17]*4)
        self.assertEqual([(r["phase"], r["commands"], r["wrongReplies"]) for r in trials[16:]],
                         [(0, 513, 0), (1, 513, 0)])
        self.assertTrue(all(r["level"] == "RTL replay" for r in trials))
