from copy import deepcopy
from unittest import TestCase

from physical import joint_final as final, joint_repeat as repeat
from v2.report import read


class CombinedLayout(TestCase):
    def test_release_and_negative_controls_are_tied_to_one_netlist(self):
        report = read("joint-final")
        final.validate(report)
        self.assertEqual(report["selected"], "aligned")
        self.assertEqual(report["supply_terminals"], 156)
        for fault in ("old layout", "old firmware", "nominal setup", "SPEF", "precheck", "disconnected",
                      "bad reset", "lost pin event", "timing model", "fine", "SRAM", "short", "control", "scope"):
            bad = deepcopy(report)
            if fault == "old layout":
                bad["database"] = read("hold-final")["database"]
            elif fault == "old firmware":
                bad["firmware"] = read("hold-final")["firmware"]
            elif fault == "nominal setup":
                bad["route"]["corners"]["nom_slow_1p08V_125C"]["setup_ns"] -= .01
            elif fault == "SPEF":
                bad["windows"]["spef_sha256"] = "b"*64
            elif fault == "precheck":
                bad["route"]["prechecks"] -= 1
            elif fault == "disconnected":
                bad["metrics"]["design__disconnected_pin__count"] = 1
            elif fault == "bad reset":
                bad["cold"]["unknown_first"] = 1
            elif fault == "lost pin event":
                bad["waveforms"]["rows"][0]["events"] -= 1
            elif fault == "timing model":
                bad["sdf"] = read("hold-final")["sdf"]
            elif fault == "fine":
                bad["fine"] = read("joint-grid-09")
            elif fault == "SRAM":
                final.margins.point(bad["fine"], "slow", 300, 615)["setup"]["end"] = "_64259_/D"
            elif fault == "short":
                bad["paths"][0]["hold_ns"] = -.000001
            elif fault == "control":
                point = final.margins.point(bad["stress"], "fast", 350)["hold"]
                point.update(violations=0, worst_ns=.01, tns_ns=0)
            else:
                bad["silicon_signoff"] = True
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                final.validate(bad)

    def test_no_stale_repeat_or_normalization_of_measurements(self):
        record = read("joint-repeat")
        repeat.validate(record)
        self.assertEqual(len(record["sweeps"]), 30)
        for fault in ("parent", "log", "precheck", "GDS", "DEF", "rehashed", "grid", "trace", "firmware", "claim"):
            bad = deepcopy(record)
            if fault == "parent":
                bad["parent_database"] = record["database"]
            elif fault == "log":
                bad["edit_log"] = read("joint-final")["edit_log"]
            elif fault == "precheck":
                bad["precheck"] = read("joint-final")["precheck_sha256"]
            elif fault == "GDS":
                bad["dated"]["gds"]["common"] = "0"*64
            elif fault == "DEF":
                bad["exact"]["def"] = "0"*64
            elif fault == "rehashed":
                bad["exact"]["odb"] = "3"*64
                bad["contents"] = repeat.oe_rebuild.fingerprint(
                    [bad["exact"], {k: v["common"] for k, v in bad["dated"].items()}])
            elif fault == "grid":
                bad["sweeps"].popitem()
            elif fault == "trace":
                bad["traces"].pop()
            elif fault == "firmware":
                bad["firmware"]["packets"] -= 1
            else:
                bad["silicon_signoff"] = True
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                repeat.validate(bad)

    def test_portable_comparison_only_normalizes_dates(self):
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from physical import joint_check as jc

        def spef(date, cap=b"0.123"):
            return b'*DATE "' + date + b'"\n*D_NET net ' + cap + b'\n'

        original = spef(b"first")
        published = dict(exact={"nl": sha256(b"logic").hexdigest()},
                         dated={"spef": {"common": jc.rebuild.canonical(original, "spef")}})
        with TemporaryDirectory() as tmp, patch.object(jc.oe_rebuild, "EXACT", {"nl": "net.v"}), \
                patch.object(jc.rebuild, "DATED", {"spef": "parasitics"}):
            folder = Path(tmp)
            net, wires = folder/"net.v", folder/"parasitics"
            net.write_bytes(b"logic")
            wires.write_bytes(spef(b"second"))
            report = dict(route={"hashes": {"gds": "unused"}}, sdf={},
                          windows={"spef_sha256": jc.digest(wires)})
            jc.design_files(folder, report, published)
            wires.write_bytes(original)
            with self.assertRaisesRegex(ValueError, "another run"):
                jc.design_files(folder, report, published)
            wires.write_bytes(spef(b"second", b"0.124"))
            report["windows"]["spef_sha256"] = jc.digest(wires)
            with self.assertRaisesRegex(ValueError, "beyond date"):
                jc.design_files(folder, report, published)
            net.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "changed final file"):
                jc.design_files(folder, report, published)
