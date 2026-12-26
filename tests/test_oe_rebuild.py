from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from physical import oe_rebuild as replay
from v2.report import read


class RegisteredRepeatability(TestCase):
    def test_normalization_keeps_measurements_and_negative_controls(self):
        original = read("oe-route")
        masked = replay.normalized(original)
        altered = deepcopy(original)
        altered["precheck_sha256"] = "f"*64
        altered["sdf"]["fast_1p32V_m40C"] = "f"*64
        altered["waveforms"]["rows"][0]["sdf_sha256"] = "f"*64
        self.assertEqual(masked, replay.normalized(altered))
        altered["control"]["cold"]["unknown_first"] = 0
        self.assertNotEqual(masked, replay.normalized(altered))
        altered = deepcopy(original)
        altered["waveforms"]["rows"][0]["trace_sha256"] = "f"*64
        self.assertNotEqual(masked, replay.normalized(altered))

    def test_cannot_reuse_placement_directory(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            link = base/"same"
            link.symlink_to(base, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "separate build"):
                replay.stages(base, link)

    def test_report_is_bound_to_reference_and_all_physical_stages(self):
        record = read("oe-rebuild")
        replay.validate(record)
        for key in ("commit", "stage", "route", "pass", "precheck", "odb", "mask", "date", "gate",
                    "trace", "setup", "reused", "digest", "claim"):
            data = deepcopy(record)
            if key == "commit":
                data["commit"] = "0"*40
            elif key == "stage":
                data["stages"]["36"] = "1"*64
            elif key == "route":
                data["databases"]["short"] = "f"*64
            elif key == "pass":
                data["routing"]["violations"][17] -= 1
            elif key == "precheck":
                data["prechecks"] -= 1
            elif key == "odb":
                data["exact"]["odb"] = "a"*64
            elif key == "mask":
                data["dated"]["gds"]["common"] = "e"*64
            elif key == "date":
                data["dated"]["spef"]["rebuild"] = data["dated"]["spef"]["reference"]
            elif key == "gate":
                data["firmware"]["packets"] -= 1
            elif key == "trace":
                data["traces"].pop()
            elif key == "setup":
                data["corners"]["nom_slow_1p08V_125C"]["setup_ns"] -= .0001
            elif key == "reused":
                data["repeat_report"] = data["reference"]
            elif key == "digest":
                data["semantic_digest"] = "a"*64
            else:
                data["silicon_signoff"] = True
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay.validate(data)

    def test_repeat_contains_the_same_stress_sweeps_and_an_independent_edit(self):
        from physical import hold_rebuild as hold
        record = read("hold-rebuild")
        hold.validate(record)
        for key in ("same log", "wrong parent", "wrong edit", "stale corner", "missing sweep",
                    "wrong mask", "wrong net", "reset", "claim"):
            data = deepcopy(record)
            if key == "same log":
                data["edit_log"] = read("hold-comparison")["trials"][0]["route_log"]
            elif key == "wrong parent":
                data["source_database"] = data["edited_database"]
            elif key == "wrong edit":
                data["edited_database"] = "f"*64
            elif key == "stale corner":
                data["corners"] = read("oe-rebuild")["corners"]
            elif key == "missing sweep":
                data["sweeps"].popitem()
            elif key == "wrong mask":
                data["dated"]["gds"]["common"] = "e"*64
            elif key == "wrong net":
                data["exact"]["nl"] = read("oe-rebuild")["exact"]["nl"]
            elif key == "reset":
                data["semantic_digest"] = "0"*64
            else:
                data["silicon_signoff"] = True
            with self.subTest(key=key), self.assertRaises(ValueError):
                hold.validate(data)

    def test_repeated_stress_report_is_bound_to_timing_and_counts(self):
        from physical import hold_rebuild as hold
        original = read("hold-final")
        mutated = deepcopy(original)
        mutated["stress"]["inputs"]["SPEF"] = "a"*64
        with self.assertRaises(ValueError):
            hold.measurements(mutated)
        mutated["windows"]["spef_sha256"] = mutated["stress"]["inputs"]["SPEF"]
        mutated["loads"]["spef_sha256"] = mutated["windows"]["spef_sha256"]
        self.assertEqual(hold.measurements(original), hold.measurements(mutated))
        mutated["stress"]["runs"]["fast_1p32V_m40C_600"]["rows"][1]["hold"]["violations"] -= 1
        self.assertNotEqual(hold.measurements(original), hold.measurements(mutated))
        with self.assertRaises(ValueError):
            hold.final.validate(mutated)
