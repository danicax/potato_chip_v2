from copy import deepcopy
from unittest import TestCase

from physical import margins as m
from v2.report import read


class MarginSweep(TestCase):
    def test_endpoint_reports_fail_closed(self):
        good = ("worst slack min -0.0138028\ntns min -0.0138028\n"
                "Startpoint Endpoint Slack\n---------------\n"
                "a/Q (dff) b/D (dff) -0.0138028\n"
                "c/Q (dff) d/D (dff) 0.0512514\n")
        paths, row = m.endpoints(good, "min", 2)
        self.assertEqual(set(paths), {"b/D", "d/D"})
        self.assertEqual((row["violations"], row["end"]), (1, "b/D"))
        for bad in (good.replace("d/D", "b/D"), good.replace("min", "max", 1),
                    good.replace("tns min -0.0138028", "tns min 0.0000000"),
                    good.replace("min -0.0138028", "min 0.0138028", 1),
                    good.replace("0.0512514", "NaN"), good[:good.index("c/Q")]):
            with self.assertRaises(ValueError):
                m.endpoints(bad, "min", 2)

    def test_signed_uncertainty_and_return_to_baseline(self):
        from unittest.mock import patch
        def small(ps, index):
            return (f"@@POINT {index} 600 {ps}\n"+"".join(
                f"@@EDGE {edge}\nworst slack {delay} {slack:.7f}\ntns {delay} 0.0000000\n"
                f"Startpoint Endpoint Slack\n--------\na/Q (dff) b/D (dff) {slack:.7f}\n"
                for edge, delay in m.sta.EDGES.items() for slack in [(350-ps)/1000]))
        text = small(250, 0)+small(300, 1)+small(250, 2)+"@@DONE\n"
        parse = m.endpoints
        with patch.object(m, "endpoints", side_effect=lambda b, d: parse(b, d, 1)):
            self.assertEqual(len(m.parse(text, 600)[0]), 2)
            self.assertEqual(len(m.parse(text.replace("0.0500000", "0.0499922"), 600)[0]), 2)
            for bad in (text.replace("0.0500000", "0.0499000"),
                        text.replace("0.0500000", "0.1000000"), text.replace("300", "301"),
                        text.replace("@@DONE\n", ""), text.replace("a/Q", "z/Q", 1),
                        text.replace("b/D", "new/D", 1), "Warning: incomplete\n"+text):
                with self.assertRaises(ValueError):
                    m.parse(bad, 600)

    def test_archived_stress_grid_and_controls(self):
        ref, route = read("oe-margin"), read("oe-route")
        m.check_checkpoint(ref, route)
        self.assertEqual(sum(len(r["rows"]) for r in ref["runs"].values()), 48)
        for fault in ("grid", "rollback", "clock", "late", "masked", "tns", "data", "endpoint", "script"):
            bad = deepcopy(ref)
            fast = bad["runs"]["fast_1p32V_m40C_500"]
            row = m.point(bad, "fast", 300)["hold"]
            if fault == "grid":
                fast["rows"].pop()
            elif fault == "rollback":
                fast["return_to_baseline"] = False
            elif fault == "clock":
                fast["rows"][2]["uncertainty_ps"] = 285
            elif fault == "late":
                row["worst_ns"] -= 0.001
            elif fault == "masked":
                row["violations"] = 3
            elif fault == "tns":
                row["tns_ns"] = 0
            elif fault == "data":
                bad["inputs"]["SPEF"] = "d"*64
            elif fault == "endpoint":
                bad["endpoint_count"] -= 1
            else:
                fast["script"] = "0"*64
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                m.check_checkpoint(bad, route)
