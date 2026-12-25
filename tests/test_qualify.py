"""Frozen case membership and non-vacuous V2 scoring."""
from collections import Counter
import unittest
from unittest.mock import patch

from evals.lab.parallel import program
from v2 import qualify as q


class Qualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pool = q.workloads()
        cls.records = [dict(tier=t, name=c.name, family=c.family,
                            groups=len(program(c.profile)), clocks=c.clocks, reads=1)
                       for t, c in pool]
        cls.all_matched = dict.fromkeys(range(len(pool)))

    def test_frozen_families_and_capacity(self):
        required = [r for r in self.records if r["tier"] == "required"]
        self.assertEqual(Counter(r["family"] for r in required),
                         {"sensor": 20, "inject": 71, "recovery": 12, "discovery": 50, "tracking": 56})
        self.assertEqual(Counter(r["groups"] for r in required), {1: 124, 2: 35, 3: 50})
        self.assertEqual({r["name"] for r in self.records if r["tier"] == "ambiguous"},
                         {f"foreign-{i}" for i in range(7)})
        self.assertEqual(len({(r["tier"], r["name"]) for r in self.records}), 327)

    def test_missing_or_changed_input(self):
        with patch.object(q, "digest", return_value="changed"), self.assertRaises(ValueError):
            q.workloads()
        with self.assertRaises(ValueError):
            q.summarize(self.records, 3, {})
        with self.assertRaises(ValueError):
            q.summarize(self.records, 2, self.all_matched)
        with self.assertRaises(ValueError):
            q.summarize(self.records[:-1], 3, dict.fromkeys(range(326)))

    def test_small_image_sweep_never_counts_skips(self):
        for n, passes in ((1, 124), (2, 159), (3, 209)):
            attempted = {i: None for i, r in enumerate(self.records) if r["groups"] <= n}
            row = q.summarize(self.records, n, attempted)
            self.assertEqual(row["eligible"], n == 3)
            self.assertEqual(row["counts"]["required"]["pass"], passes)
            self.assertEqual(row["counts"]["required"]["unsupported"], 209 - passes)

    def test_scoring_a_divergence_and_failing_peer(self):
        for tier in q.TOTALS:
            i = next(i for i, r in enumerate(self.records) if r["tier"] == tier)
            bad = dict(self.all_matched)
            bad[i] = "host 123"
            expected = tier in ("optional", "ambiguous")
            row = q.summarize(self.records, 3, bad)
            self.assertEqual(row["eligible"], expected)
            self.assertEqual(row["mismatches"][0]["name"], self.records[i]["name"])
            records = list(self.records)
            records[i] = dict(records[i], rule="late")
            row = q.summarize(records, 3, self.all_matched)
            self.assertEqual(row["eligible"], expected)
            self.assertEqual(row["counts"][tier]["fail"], 1)

    def test_real_host_path_has_no_double_scheduling(self):
        from v2.lab_backend import encode
        from chip.asm import image
        from evals.lab import cases
        from evals.lab.contract import judge
        case = next(c for c in cases() if c.family == "tracking")
        code = program(case.profile)
        trace, data, reads, n = encode(case.stimulus(), code)
        judge(case, trace)
        self.assertEqual(n, len(image(case.pins, code)))
        self.assertEqual(len(data) % 8, 0)
        self.assertEqual(data[2::8][:4], bytes([0, 0, 0, 1]))
        self.assertEqual(data[4*8], 0x10)
        self.assertEqual(data[5*8:(5+n)*8:8], image(case.pins, code))
        self.assertTrue(all(uio & 128 for uio in data[5*8+1:(5+n)*8:8]))
        self.assertEqual(sum(data[3::8]), reads)
        self.assertGreater(reads, 0)
        for command, pads, sample in zip(data[::8], data[1::8], data[3::8]):
            self.assertEqual(sample, not (pads & 128) and command == 0x60)
