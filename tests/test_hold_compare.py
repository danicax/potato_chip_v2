from copy import deepcopy
from unittest import TestCase

from physical import hold_compare as hc
from v2.report import read


class HoldTrials(TestCase):
    def test_inserted_gate_is_on_one_data_pin_with_both_supplies(self):
        original = " dff _64560_ (.D(old));"
        changed = (" sg13cmos5l_buf_4 eco_margin64560 (.A(old),.VDD(VPWR),.VSS(VGND),.X(eco_margin64560_net));"
                   " dff _64560_ (.D(eco_margin64560_net));")

        def verify(text):
            hc.verify_insertion(original, text, [64560], mixed=True, powered=True)
        verify(changed)
        for bad in (changed.replace("buf_4", "buf_8"), changed.replace(".VDD(VPWR),", ""),
                    changed.replace(".A(old)", ".A(foreign)"), changed.replace("VPWR", "VGND"),
                    changed.replace(".VSS", ".VSS(VGND),.VSS"), changed.replace(".D(eco_margin64560_net)", ".D(old)"),
                    changed + " dff _64561_ (.D(eco_margin64560_net));"):
            with self.subTest(netlist=bad), self.assertRaises(ValueError):
                verify(bad)

    def test_selection_does_not_trade_away_setup_or_relax_all_fail(self):
        ref = {"route": {"corners": {"slow": {"setup_ns": 0.306}}}}

        def row(name, setup, hold, area, violations=0):
            return dict(name=name, extra_area_um2=area,
                        timing={"c": dict(hold_ns=hold, setup_ns=setup, violations=violations)})
        bad = [row("unsafe", 0.305, 0.080, 1, 1), row("late", 0.3049, 0.081, 1),
               row("border", 0.306, 0.050, 1)]
        self.assertIsNone(hc.select(bad, ref))
        trials = bad + [row("small", 0.306, 0.051, 1), row("big", 0.305, 0.060, 10)]
        self.assertEqual(hc.select(trials, ref), "big")
        self.assertEqual(hc.select(trials + [row("tie", 0.305, 0.060, 5)], ref), "tie")

    def test_evidence_is_bound_to_each_trial(self):
        report, ref = read("hold-comparison"), read("oe-route")
        hc.validate(report, ref)
        self.assertEqual(report["selected"], "hold50")
        for fault in ("wrong cell", "wrong trial", "wrong choice", "changed recipe",
                      "missing endpoint", "wrong threshold", "missing guard", "mixed SPEF"):
            bad = deepcopy(report)
            first, second, third = bad["trials"]
            if fault == "wrong cell":
                third["connectivity"]["added"][hc.DELAY] += 1
            elif fault == "wrong trial":
                third["database"] = second["database"]
            elif fault == "wrong choice":
                bad["selected"] = "balanced"
            elif fault == "changed recipe":
                bad["sources"]["physical/oe_margin/hold.tcl"] = "1"*64
            elif fault == "missing endpoint":
                second["targets"].pop()
            elif fault == "wrong threshold":
                first["threshold_ps"] = 60
            elif fault == "missing guard":
                second["proof"]["guard_equivalence"] = False
            else:
                third["stress"]["inputs"]["SPEF"] = second["stress"]["inputs"]["SPEF"]
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                hc.validate(bad, ref)
