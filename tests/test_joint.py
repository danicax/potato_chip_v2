from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from physical import joint_grid as grid, joint_review as jr, margins
from physical.oe_margin import joint
from v2.report import read


class JointTiming(TestCase):
    def test_published_failures_and_selection_guards(self):
        baseline = read("hold-final")
        stress = baseline["stress"]
        self.assertFalse(jr.qualifies(stress, baseline))
        self.assertEqual(jr.minimum(stress, 300, 600, "hold"), -0.0123568)
        self.assertEqual(margins.point(stress, "fast", 300, 600)["hold"]["violations"], 6)
        self.assertIsNone(jr.select([], baseline))

        def sample(n, ws, setup, nominal, electrical=0):
            data = deepcopy(stress)
            margins.point(data, "slow", 250)["setup"]["worst_ns"] = nominal
            margins.point(data, "fast", 310)["hold"]["worst_ns"] = .001
            margins.point(data, "fast", 300, 600)["hold"]["worst_ns"] = ws
            margins.point(data, "slow", 300, 600)["setup"]["worst_ns"] = setup
            return dict(name=f"j{n}", cutoff_ps=n, stress=data, extra_area_um2=n+1, timing={"test": dict(violations=electrical)})
        bad = [sample(0, .012, .03, .30398), sample(1, .01, .03, .305, 1),
               sample(2, 0, .03, .305), sample(3, .012, -.001, .305)]
        self.assertIsNone(jr.select(bad, baseline))
        good = [sample(5, .005, .025, .304), sample(10, .010, .002, .305)]
        self.assertEqual(jr.select(good+bad, baseline), "j5")
        self.assertEqual(jr.select([sample(0, .005, .025, .305), *good], baseline), "j0")

    def test_changed_raw_input_is_rejected_before_routing(self):
        with TemporaryDirectory() as temp:
            raw = Path(temp)
            (raw/(joint.FAST+".log")).write_text("@@DONE\n")
            with self.assertRaisesRegex(ValueError, "stress log"):
                joint.ranked(raw)

    def test_joint_critical_paths(self):
        data = read("joint-trials")
        jr.validate(data)
        ranking = data["ranked"]
        self.assertEqual(joint.targets(ranking, 0), [64559, 64560, 65298, 65076, 65075, 65074])
        self.assertNotIn(65298, jr.hc.TARGETS)
        for cutoff, count in joint.CUTOFFS.items():
            ids = joint.targets(ranking, cutoff)
            self.assertEqual(len(ids), count)
            shell, tcl = joint.recipe(ranking, cutoff)
            self.assertIn(joint.PARENT, shell)
            self.assertIn("set targets {"+" ".join(map(str, ids))+"}", tcl)
            self.assertIn("if {$n == 64560}", tcl)
            self.assertNotIn("lappend targets", tcl)
        for fault in ("stale ranking", "mixed input", "missing path", "missing guard", "wrong delay",
                      "wrong target", "wrong cutoff", "duplicate", "selection", "promoted", "timing",
                      "wrong orientation", "wrong netlist", "wrong capacitance"):
            bad = deepcopy(data)
            first, second, third, last = bad["trials"]
            if fault == "stale ranking":
                bad["ranked"][2]["hold_ns"] = .0001
            elif fault == "mixed input":
                first["stress"]["inputs"]["SPEF"] = second["windows"]["spef_sha256"]
            elif fault == "missing path":
                last["paths"].pop()
            elif fault == "missing guard":
                first["proof"]["stuck_enable_rejected"] = False
            elif fault == "wrong delay":
                second["connectivity"]["added"][jr.hc.DELAY] += 1
            elif fault == "wrong target":
                first["targets"][2] = 64571
            elif fault == "wrong cutoff":
                first["cutoff_ps"] = 10
            elif fault == "duplicate":
                first["database"] = last["database"]
            elif fault == "selection":
                bad["selected"] = "j10"
            elif fault == "wrong orientation":
                bad["placement"]["moves"]["eco_margin64559"][1][-1] = "N"
            elif fault == "wrong netlist":
                last["windows"]["netlist_sha256"] = first["windows"]["netlist_sha256"]
            elif fault == "wrong capacitance":
                last["coupling"]["net18502"]["coupled_ff"] = 0.7
            elif fault == "promoted":
                bad["release"] = True
            else:
                last["paths"][0]["hold_ns"] = -5
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                jr.validate(bad)

    def test_finer_variation_controls(self):
        ref = read("hold-final")
        data = read("joint-grid-09")
        grid.validate(data, ref["stress"])
        for fault in ("source", "endpoint", "grid", "rollback", "load", "slack", "variation"):
            bad = deepcopy(data)
            run = bad["runs"][joint.FAST.replace("_600", "_605")]
            if fault == "source":
                bad["source"] = "0"*64
            elif fault == "endpoint":
                bad["endpoint_count"] = 1
            elif fault == "grid":
                bad["runs"].popitem()
            elif fault == "rollback":
                run["return_to_baseline"] = False
            elif fault == "load":
                bad["inputs"]["SPEF"] = "1"*64
            elif fault == "slack":
                run["rows"][1]["hold"]["worst_ns"] -= 0.001
            else:
                run["rows"] = bad["runs"][joint.FAST.replace("_600", "_610")]["rows"]
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                grid.validate(bad, ref["stress"])

    def test_spef_parser_handles_reversed_nodes_and_checks_units(self):
        text = ("*C_UNIT 1 PF\n*NAME_MAP\n*1 net18502\n*2 eco_margin65298_net\n"
                "*3 _06061_\n*4 eco_margin64559_net\n*10 some_other_wire\n"
                "*D_NET *1 0.040\n*CAP\n1 *1:1 0.024\n2 *1:1 *2:3 0.0003\n"
                "3 *2:4 *1:2 0.0004\n4 *1:1 *10:34 0.003\n*RES\n*END\n"
                "*D_NET *3 0.050\n*CAP\n1 *3:1 0.04\n*RES\n*END\n")
        with TemporaryDirectory() as tmp:
            spef = Path(tmp)/"test.spef"
            spef.write_text(text)
            result = jr.coupling(spef)
            self.assertEqual(result["net18502"]["coupled_ff"], 0.7)
            self.assertEqual(result["_06061_"]["coupled_ff"], 0)
            for bad in (text.replace("1 PF", "1 FF"), text.replace("net18502", "unknown"),
                        text.replace("eco_margin64559_net", "wrong"), text + "*D_NET *1 0.02\n"):
                spef.write_text(bad)
                with self.assertRaises(ValueError):
                    jr.coupling(spef)
