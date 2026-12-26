"""Pin-level fault cases, loader controls and checks for stale evidence or layout."""
from copy import deepcopy
import gzip
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from chip import host
from experiments import registered_oe as oe, loader_guard
from physical import checkpoint_release as release
from v2 import boundary, boundary_bus as bus, bounded_i2c, cdc_audit
from v2.builder import example
from v2.loader_trials import Port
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

    def test_valid_guarded_programs_reply(self):
        # A guard that rejected all longer images would pass the bit-flip sweep.
        tick = bus.simulator(loader_guard.design())
        port = Port(tick)
        for name in ("xor", "mixed"):
            program = example(name)
            port.send(loader_guard.load(program.image))
            port.probe(program, 0xb7)
        judge = bus.play.load("i2c", "judge")
        case = judge.Case("guarded register read", 0xa6, {9: 960})
        with patch.object(host, "load", loader_guard.load):
            trace, words, _, _ = bus.exchange(tick, case, bounded_i2c.image())
        judge.judge(case, trace, words)

    def test_bus_held_low_before_start(self):
        # Keep the selected pins low through reset and loading, before the
        # synchronizers can ever see a false idle level.
        program = bounded_i2c.image()
        for rtl, load in [(oe.design(), host.load), (loader_guard.design(), loader_guard.load)]:
            tick = bus.simulator(rtl)
            for low in (1, 2, 3):
                with self.subTest(loader=load.__module__, low=low):
                    pins = 127 ^ low
                    for ctl in [2]*4 + [3]*5:
                        self.assertFalse(tick(0, pins, ctl) & 0xff00)
                    for data, byte in load(program):
                        self.assertFalse(tick(byte, pins | (data << 7), 3) & 0xff00)
                    stream = bytearray()
                    for _ in range(2000):
                        q = tick(host.READ, pins, 3)
                        self.assertFalse(q & 0xff00)
                        if q >> 16 or len(stream) % 5:
                            stream.append(q >> 16)
                    self.assertEqual(len(stream), 5)
                    self.assertEqual(host.records(stream), [(1, 0, 0, 1160, (bounded_i2c.TIMEOUT,))])
                    self.assertEqual(tick(host.STATUS, pins, 3) >> 16, 2)

    def test_target_prevents_stop(self):
        judge = bus.play.load("i2c", "judge")

        class NoStop(judge.Case):
            def peer(self):
                target = super().peer()
                drive = next(target)
                falls, last = 0, "1"
                for t in range(self.limit):
                    # After the data and final NACK, hold SDA through STOP.
                    if falls == 38:
                        drive["p1"] = "0"
                    row = yield drive
                    clk = row["p0"].level
                    falls += (last, clk) == ("1", "0")
                    last = clk
                    if t + 1 < self.limit:
                        drive = target.send(row)

        case = NoStop("missing STOP", 0x5a, {})
        trace, words, _, status = bus.exchange(bus.simulator(), case, bounded_i2c.image())
        release = 1 + max(i for i, row in enumerate(trace.ticks) if row["p1"].chip == "0")
        self.assertEqual(trace.levels("p0").count("01"), 38)
        self.assertTrue(all(row["p0"].level == "1" and row["p1"].level == "0" and
                            row["p0"].chip == row["p1"].chip == "Z" for row in trace.ticks[release:]))
        self.assertEqual(len(words), 1)
        when, kind, result = words[0]
        self.assertEqual((kind, result, status), ("word", bounded_i2c.TIMEOUT, 2))
        self.assertTrue(1152 <= when - release <= 1200)

    def test_wrong_gds_rejected_before_unpack(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "tt_um_lanes.gds.gz").write_bytes(gzip.compress(b"wrong layout"))
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                release.unpack(path / "out", path)
            self.assertFalse((path / "out").exists())
