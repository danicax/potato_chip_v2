from unittest import TestCase
from v2.iterate import rank, JOBS
from v2.report import read
from v2.builder import VARIANTS


class Iterate(TestCase):
    def samples(self):
        return [dict(variant=v,groups=g,job=j,lanes=4,min_gap=4,frames=32,
                     best_observed=3,worst_observed=3)
                for v in VARIANTS for g in (1,2,3) for j in JOBS]

    def test_capacity_overrides_smaller_area(self):
        q=read("qualification")
        maps=read("physical")
        rows=rank(self.samples(),q,maps)
        self.assertEqual([(r["variant"],r["groups"]) for r in rows if not r["rejected"]],[("extended",3)])
        q["groups"][-1]["eligible"]=False
        self.assertTrue(all(r["rejected"] for r in rank(self.samples(),q,maps)))

    def test_cannot_skip_slow_variant(self):
        samples=self.samples()
        q=read("qualification")
        maps=read("physical")
        for altered in (samples[:-1],samples+[samples[-1]]):
            with self.assertRaises(ValueError):
                rank(altered,q,maps)
        samples[-1]["worst_observed"]=5
        samples[-1]["min_gap"]=8
        self.assertTrue(all(r["rejected"] for r in rank(samples,q,maps)))
