from copy import deepcopy
from unittest import TestCase

from physical import hold_final as hf
from v2.report import read


class FinalHoldChecks(TestCase):
    def test_reference_path_counts_match_separate_sweeps(self):
        ref = read("oe-route")
        paths, corners = ref["path_reports"], ref["route"]["corners"]
        hf.audit_paths(paths, corners, read("oe-margin"))
        paths["nom_fast_1p32V_m40C"]["hold"]["below_50ps"] -= 1
        with self.assertRaises(ValueError):
            hf.audit_paths(paths, corners, read("oe-margin"))

    def test_final_candidate_rejects_stale_evidence_and_failed_controls(self):
        report, ref = read("hold-final"), read("oe-route")
        hf.validate(report)
        for fault in ("setup", "hold", "baseline gates", "baseline SPEF", "wrong trial", "rail",
                      "LVS", "count type", "reset", "first edge", "firmware", "pulse", "loads",
                      "short paths", "missing timing", "wrong SDF", "unverified claim"):
            data = deepcopy(report)
            if fault in ("setup", "hold"):
                variable = "nom_slow_1p08V_125C" if fault == "setup" else "nom_fast_1p32V_m40C"
                data["route"]["corners"][variable][fault+"_ns"] = 0.001
            elif fault == "baseline gates":
                data["gates"] = ref["gates"]
            elif fault == "baseline SPEF":
                data["windows"]["spef_sha256"] = ref["windows"]["spef_sha256"]
            elif fault == "wrong trial":
                data["selected"] = "balanced"
            elif fault == "rail":
                data["supply_terminals"] -= 1
            elif fault == "LVS":
                data["metrics"]["design__lvs_error__count"] = 1
            elif fault == "count type":
                data["metrics"]["design__disconnected_pin__count"] = False
            elif fault == "reset":
                data["proof"]["reset_and_disable"] = False
            elif fault == "first edge":
                data["cold"]["unknown_first"] = 1
            elif fault == "firmware":
                data["firmware"]["output_sha256"] = "f"*64
            elif fault == "pulse":
                data["waveforms"]["rows"][0]["nonpositive"] = 1
            elif fault == "loads":
                data["loads"]["rows"].pop()
            elif fault == "short paths":
                data["path_reports"]["nom_fast_1p32V_m40C"]["hold"]["below_100ps"] += 1
            elif fault == "missing timing":
                data["arrivals_ps"].pop()
            elif fault == "wrong SDF":
                data["sdf"] = ref["sdf"]
            else:
                data["silicon_signoff"] = True
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                hf.validate(data)
