"""The measured delay trial is distinct from a complete routed release."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from physical import margins, sram_protect as protect
from physical.oe_margin import sram_guard as guard
from v2.report import read


class SRAMProtection(TestCase):
    def test_hold_trial(self):
        data = read("sram-protection")
        protect.validate(data)
        self.assertIs(data["release"], False)
        self.assertIs(data["qualified"], False)
        parent = guard.winner()["stress"]
        setup = lambda r: margins.point(r, "slow", 250)["setup"]["worst_ns"]
        self.assertAlmostEqual(setup(parent)-setup(data["stress"]), .004695, places=6)
        self.assertAlmostEqual(margins.point(data["stress"], "fast", 300, 750)["hold"]["worst_ns"],
                               .0039898, places=7)
        self.assertEqual(len(data["ranked"]), 12)
        self.assertEqual(sum(r["hold_ns"] < 0 for r in data["ranked"]), 6)
        self.assertEqual(data["area_um2"], 195.9552)
        self.assertEqual(protect.targets(data["protected"]), protect.targets(data["ranked"]))
        self.assertTrue(all(r["hold_ns"] > 0 for r in data["protected"]))

    def test_missing_or_relabelled_evidence(self):
        original = read("sram-protection")
        for field in ("release", "parent", "qualified", "area", "rank", "missing", "logic",
                      "proof", "corner", "negative", "target", "reset"):
            data = deepcopy(original)
            if field == "release":
                data["release"] = True
            elif field == "parent":
                data["parent"] = data["database"]
            elif field == "qualified":
                data["qualified"] = not data["qualified"]
            elif field == "area":
                data["area_um2"] -= 1
            elif field == "rank":
                data["ranked"][-1]["hold_ns"] += .00001
            elif field == "missing":
                data["protected"].pop()
            elif field == "logic":
                data["connectivity"]["added"][protect.hc.DELAY] -= 1
            elif field == "proof":
                data["proof"]["stuck_enable_rejected"] = False
            elif field == "corner":
                data["timing"].popitem()
            elif field == "negative":
                margins.point(data["stress"], "fast", 300, 750)["hold"]["worst_ns"] = -.001
            elif field == "target":
                data["protected"][0]["setup_ns"] = -1
            else:
                data["cold"]["unknown_first"] = 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                protect.validate(data)

    def test_stale_source_log(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/"fast_1p32V_m40C_750.log").write_text("@@DONE\n")
            with self.assertRaisesRegex(ValueError, "guard log"):
                guard.ranking(folder, guard.winner()["stress"])

    def test_no_borrowing_from_other_corners(self):
        data = read("sram-protection")
        parent = guard.winner()["stress"]
        self.assertFalse(protect.qualifies(parent, parent))
        for ps, bp in ((300, 750), (310, 500), (300, 600), (250, 500)):
            for c, edge in (("slow", "setup"), ("fast", "hold")):
                stress = deepcopy(data["stress"])
                margins.point(stress, c, ps, bp)[edge]["worst_ns"] = 0
                with self.subTest(ps=ps, bp=bp, edge=edge):
                    self.assertFalse(protect.qualifies(stress, parent))
