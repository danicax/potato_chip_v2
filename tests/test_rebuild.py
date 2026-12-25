from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase

from physical import rebuild


class RebuildTest(TestCase):
    def test_dates_are_the_only_ignored_gds_fields(self):
        def record(num, dtype, payload=b""):
            return pack(">HBB", 4 + len(payload), num, dtype) + payload

        def stream(day, layer):
            date = pack(">12H", *([2026, 12, day, 10, 8, 5] * 2))
            return (record(0, 2, b"\x00\x03") + record(1, 2, date) + record(5, 2, date)
                    + record(13, 2, pack(">H", layer)) + record(7, 0) + record(4, 0))

        first = rebuild.canonical(stream(4, 10), "gds")
        self.assertEqual(first, rebuild.canonical(stream(5, 10), "gds"))
        self.assertNotEqual(first, rebuild.canonical(stream(4, 11), "gds"))
        for damaged in (stream(4, 10)[:-1], b"", bytes(16), stream(4, 10) + b"\x01"):
            with self.assertRaises(ValueError):
                rebuild.canonical(damaged, "gds")

    def test_dont_ignore_timing_changes(self):
        for tag, stamp in (("spef", b'*DATE "Monday"'), (rebuild.vr.CORNERS[0], b' (DATE "Monday")')):
            data = stamp + b"\n(C 21.370)\n"
            key = rebuild.canonical(data, tag)
            self.assertEqual(key, rebuild.canonical(data.replace(b"Monday", b"Tuesday"), tag))
            self.assertNotEqual(key, rebuild.canonical(data.replace(b"370", b"371"), tag))
            with self.assertRaises(ValueError):
                rebuild.canonical(data + data, tag)

    def test_no_shared_artifacts(self):
        with TemporaryDirectory() as tmp:
            a, b = (Path(tmp) / n for n in ("a", "b"))
            a.write_bytes(b"abc")
            b.symlink_to(a)
            with self.assertRaises(ValueError):
                rebuild.exact(a, b)

    def test_rebuild_control_and_replay_are_required(self):
        from copy import deepcopy
        from v2.report import read
        evidence = read("rebuild")
        rebuild.validate(evidence)
        for variant in ("db", "slack", "pulse", "mask", "gate", "control", "scope"):
            altered = deepcopy(evidence)
            if variant == "db":
                altered["stages"]["47"] = "0" * 64
            if variant == "slack":
                next(iter(altered["repaired"]["corners"].values()))["setup_ns"] -= .001
            if variant == "pulse":
                altered["release"]["traces"].pop()
            if variant == "mask":
                altered["repaired"]["dated"]["gds"].pop("common")
            if variant == "gate":
                altered["gates"]["clocks"] -= 1
            if variant == "control":
                altered["original"]["counts"]["design__max_slew_violation__count"] = 0
            if variant == "scope":
                altered["silicon"] = True
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                rebuild.validate(altered)
