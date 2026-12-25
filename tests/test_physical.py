import json
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from physical import pin_windows, timing, verify_route
from v2 import physical as p


class PhysicalTests(unittest.TestCase):
    def test_sram_and_clock_contract(self):
        for g in range(1, 4):
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / "fresh"
                p.bundle(path, "extended", g)
                config = json.loads((path / "src/config.json").read_text())
                project = (path / "src/project.sv").read_text()
                self.assertEqual(config["CLOCK_PERIOD"], 16.666)
                self.assertEqual(config["SIGNOFF_SDC_FILE"], "dir::signoff.sdc")
                self.assertIn("-period 20.8330 ", (path / "src/signoff.sdc").read_text())
                self.assertIn('tiles: "8x4"', (path / "info.yaml").read_text())
                self.assertEqual(config["meta"]["substituting_steps"],
                                 {"+OpenROAD.GeneratePDN": "Project.ExtendPowerStripes"})
                self.assertEqual(len(config["MACROS"][p.CELL]["instances"]), g)
                self.assertEqual(len(config["PDN_MACRO_CONNECTIONS"]), 2 * g)
                self.assertIn(f"demand(len(cuts) == {g * 15},", (path / "odb_stripes.py").read_text())
                self.assertEqual(project.count(f"{p.CELL} sram"), g)
                self.assertNotIn("module lane_memory", project)
                for i in range(g):
                    self.assertIn(f"{p.CELL} sram{i} (", project)
                    self.assertIn(f"sram{i} VPWR VGND VDDARRAY! VSS!", config["PDN_MACRO_CONNECTIONS"])
                for line in (path / "source.sha256").read_text().splitlines():
                    expected, name = line.split()
                    self.assertEqual(expected, p.digest(path / name))
                with self.assertRaises(FileExistsError):
                    p.bundle(path, "extended", g)

    def test_all_maps_are_distinct(self):
        hashes = {sha256(p.fixed_rtl(name, g).encode()).hexdigest()
                  for name in (p.V1, *p.NAMES) for g in range(1, 4)}
        self.assertEqual(len(hashes), 15)

    @unittest.skipUnless(shutil.which("iverilog"), "requires Icarus")
    def test_sram_wrapper_elaborates(self):
        with tempfile.TemporaryDirectory() as d:
            for name, g in (("fused", 1), ("lean", 2), ("mirror", 3), ("extended", 3)):
                f = Path(d) / "project.sv"
                f.write_text(p.fixed_rtl(name, g))
                subprocess.run(["iverilog", "-DSIM", "-g2012", "-s", p.TOP, "-tnull", str(f),
                                str(p.ROOT / "pulse/rtl/sram_256x32_sim.v")], check=True)

    def test_gate_accounting_rejects_unmapped_logic(self):
        cells = {p.CELL: 2, "sg13cmos5l_dfrbpq_1": 3}
        sample = dict(num_cells_by_type=cells, area=10)
        self.assertEqual(p.area(sample, 2)["flops"], 3)
        with self.assertRaises(ValueError):
            p.area(sample, 3)
        for invalid in ("$add", "sg13cmos5l_dlatch_1"):
            with self.assertRaises(ValueError):
                p.area(dict(sample, num_cells_by_type={**cells, invalid: 1}), 2)

    def test_archive_rejects_stale_net_and_pin_margin(self):
        archive = p.ROOT / "evidence"
        report, times, pins = (archive / f for f in
            ("physical.json", "physical-timing.json", "physical-windows.json"))
        self.assertEqual(p.audit(report, times, pins), 15)
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "changed.json"
            data = json.loads(times.read_text())
            data["rows"]["extended-g3"]["netlist_sha256"] = "0" * 64
            bad.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                p.audit(report, bad, pins)
            data = json.loads(pins.read_text())
            row = data["corners"]["slow_1p08V_125C"]["by_launch"]["fast_msb"][0]
            row["turn_on_ns"] += 1
            bad.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                p.audit(report, times, bad)

    def test_timing_rejects_bad_corner_and_route(self):
        m = dict.fromkeys(verify_route.COUNTS, 0)
        m["design__instance__count__class:macro"] = 3
        m["design__die__bbox"] = "0.0 0.0 1724.16 710.64"
        for corner in verify_route.CORNERS:
            for edge in ("setup", "hold"):
                m[f"timing__{edge}__ws__corner:{corner}"] = 0.01
                m[f"timing__{edge}_vio__count__corner:{corner}"] = 0
        self.assertEqual(len(verify_route.metrics(m, 3)), 3)
        for corner in verify_route.CORNERS:
            bad = f"timing__hold__ws__corner:{corner}"
            for v in (0, -0.02, float("nan")):
                with self.assertRaises(ValueError):
                    verify_route.metrics({**m, bad: v}, 3)
        with self.assertRaises(ValueError):
            verify_route.metrics(dict(m, route__drc_errors=1), 3)

    def test_pin_pair_bounds(self):
        vals = pin_windows.margins(dict(on=0.3, off=1.0, early=0.1, late=0.8))
        self.assertEqual(vals["turn_on_ns"], -0.5)
        self.assertEqual(vals["release_same_edge_ns"], -0.9)
        self.assertEqual(vals["release_if_held_one_cycle_ns"], 19.683)
        with self.assertRaises(ValueError):
            pin_windows.margins(dict(on=0.3, off=1.0, early=1.1, late=0.8))
        with self.assertRaises(ValueError):
            pin_windows.parse("Startpoint: test")
        self.assertEqual(len(pin_windows.queries()), 28)

    def test_mapper_fails_closed_for_incomplete_timing(self):
        log = ("worst slack max 8.30930\nworst slack min -0.39209\n"
               "tns max 0.00000\ntns min -15.08831\n"
               "gate/A 0.06 0.07 -0.01 (VIOLATED)\nStartpoint: test\n")
        self.assertEqual(timing.parse(log)["electrical_violations"], 1)
        self.assertEqual(timing.parse(log)["hold_ns"], -0.39209)
        for bad in (log + log, log.split("tns")[0], log + "Warning: unconstrained endpoints"):
            with self.assertRaises(ValueError):
                timing.parse(bad)


if __name__ == "__main__":
    unittest.main()
