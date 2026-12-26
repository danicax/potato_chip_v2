"""Negative controls for stale claims and bad layout packages."""
from copy import deepcopy
import gzip
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from experiments import registered_oe as oe, loader_guard
from physical import checkpoint_release as release
from v2 import boundary, cdc_audit
from v2.physical import ROOT, once


class Boundary(TestCase):
    def test_archive_and_controls(self):
        r = oe.read(boundary.ARCHIVE)
        boundary.validate(r)
        for path, wrong in [
                (("bus", "bounded", "stalls", 0, "clocks"), 100000),
                (("bus", "swd", "passed"), 0),
                (("spi", "rows", 0, "wrong"), 20),
                (("loader", "images", 0, "bit_flips"), 0),
                (("guard_proof", "bypass_rejected"), False),
                (("inputs", "candidate"), r["inputs"]["reference"])]:
            changed = deepcopy(r)
            node = changed
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = wrong
            with self.assertRaises(ValueError):
                boundary.validate(changed)

    def test_bypassed_synchronizer_is_detected(self):
        rtl = oe.design()
        cdc_audit.run(rtl, "unit-clean")
        for index, replacement in enumerate(("sensed <= uio_in[6:0];", "sensed <= meta | uio_in[6:0];")):
            with self.assertRaises(ValueError):
                cdc_audit.run(once(rtl, "sensed <= meta;", replacement), "unit-bad-" + str(index))
        with self.assertRaises(ValueError):
            cdc_audit.run(once(rtl, "strobe <= strobe_meta;", "strobe <= uio_in[7];"), "unit-strobe")

    def test_guard_separation(self):
        areas = oe.read(ROOT / "evidence/loader-area.json")
        hashes = boundary.inputs()
        self.assertEqual(areas["guard_sha256"], hashes["candidate"])
        self.assertEqual(areas["reference_sha256"], hashes["reference"])
        self.assertEqual(loader_guard.prefix(b"123456789"), [0x42, 0x49, 0x4b, 0x41])
        self.assertEqual(areas["guard"]["macros"], 3)

    def test_wrong_gds_rejected_before_unpack(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "tt_um_lanes.gds.gz").write_bytes(gzip.compress(b"wrong layout"))
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                release.unpack(path / "out", path)
            self.assertFalse((path / "out").exists())
