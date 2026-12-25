"""Independent controls for the physical I/O checks. No PDK required here."""
from hashlib import sha256
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from experiments import registered_oe as oe
from physical import oe_bundle, oe_waveforms as w, release
from v2.physical import ROOT, digest


class RouteChecks(TestCase):
    def test_registered_bundle_contains_the_qualified_rtl(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "package"
            from physical.oe_review import MANIFEST
            self.assertEqual(oe_bundle.bundle(root), MANIFEST)
            meta = oe.read(root / "variant.json")
            self.assertEqual(meta["name"], oe.NAME)
            self.assertEqual(meta["rtl_sha256"], sha256(oe.design().encode()).hexdigest())
            self.assertEqual((root/"src/project.sv").read_text(), oe.design())
            files = {str(f.relative_to(root)): digest(f) for f in root.rglob("*")
                     if f.is_file() and f.name != "source.sha256"}
            self.assertEqual({p: h for h, p in (line.split() for line in
                              (root/"source.sha256").read_text().splitlines())}, files)
            self.assertEqual(files["src/signoff.sdc"], digest(ROOT/"physical/src/signoff.sdc"))
            with self.assertRaises(FileExistsError):
                oe_bundle.bundle(root)

    def test_direct_and_indirect_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stub.v"
            text = "sg13cmos5l_tiehi power (.L_HI(high));\n"
            for i, name in enumerate(w.OUTPUTS):
                text += (f"sg13cmos5l_dfrbpq_1 q{i} (.CLK(clk),.D(d{i}),.Q(n{i}),.RESET_B(high));\n"
                         f"sg13cmos5l_buf_1 b{i} (.A(n{i}),.X({name}));\n")
            path.write_text(text)
            gates, regs, meta = w.structure(path)
            self.assertEqual((len(gates), len(regs), len(meta["launch"])), (28, 14, 14))
            for before, after in (("buf_1", "mux2_1"), ("RESET_B(high)", "RESET_B(rst_n)"),
                                  ("A(n0)", "A(n1)"), ("A(n0)", "A(uio_out[0])"),
                                  ("A(n0)", "A(unresolved)"), ("CLK(clk)", "CLK(n0)")):
                with self.subTest(fault=after), self.assertRaises(ValueError):
                    path.write_text(text.replace(before, after, 1))
                    w.structure(path)

    def test_timing_engine_detects_early_drive(self):
        # Isolate the Verilog delay machinery from the physical cells.
        # Only launch flops, interconnects and a clock are present.
        gates, links, arcs = {}, {}, {}
        for i, name in enumerate(w.OUTPUTS):
            inst = f"q{i}"
            gates[name] = "dfrbpq_1", inst, "Q", {"CLK": "clk"}
            links[inst+".CLK"] = "clk", (120, 120)
            links[name] = inst+".Q", (80, 80)
            arcs[inst] = [("CLK", "", (800, 800))]
        regs = w.OUTPUTS[6::-1] + w.OUTPUTS[13:6:-1]
        cases = [dict(kind=k, pin=0, before_pins=a, after_pins=b) for k, a, b in (
            ("startup", (0, 0), (0, 0)), ("turn_on", (0, 0), (1, 1)),
            ("shift", (1, 1), (0, 1)), ("release", (0, 1), (0, 0)))]
        with tempfile.TemporaryDirectory() as tmp, patch.object(release, "CELLS", ()):
            path = Path(tmp)
            (path/"launch.txt").write_text("".join(
                f"{a:07b}{x:07b} {b:07b}{y:07b}\n"
                for (a,x), (b,y) in ((c["before_pins"], c["after_pins"]) for c in cases)))
            for skew in (500, -300, 0):
                with self.subTest(skew=skew):
                    arcs["q7"] = [("CLK", "", (800+skew, 800+skew))]
                    src = w.source(gates, regs, links, arcs, cases)
                    traces = release.simulate(path, src, cases)
                    result = w.analyze(cases, traces)
                    self.assertEqual(result["minimum_gap_ps"], skew)
                    self.assertEqual(result["nonpositive"], int(skew <= 0))
            for i, trace in ((0, [(10, 0, 1), (100, 0, 0)]),
                             (3, [(10, 1, 1), (110, 0, 1), (120, 0, 0)]),
                             (1, [(10, 1, 0)]), (2, [])):
                damaged = traces.copy()
                damaged[i] = trace
                with self.subTest(index=i), self.assertRaises(ValueError):
                    w.analyze(cases, damaged)

    def test_cold_reset_and_timing_controls(self):
        from copy import deepcopy
        from physical import oe_preflight
        from v2.report import read
        data = read("oe-preflight")
        oe_preflight.validate(data)
        for fault in ("lost_x", "unproven", "unknown", "partial", "masked", "nets", "trace"):
            bad = deepcopy(data)
            if fault == "lost_x":
                bad["original"]["cold"]["rows"][0]["first"] = "00000000"
            elif fault == "unproven":
                bad["repaired"]["proof"]["guard_equivalence"] = False
            elif fault == "unknown":
                bad["repaired"]["cold"]["rows"][0]["first"] = "000x000x"
            elif fault == "partial":
                bad["repaired"]["cold"]["rows"].pop()
            elif fault == "masked":
                bad["synthetic"][-1]["nonpositive"] = 0
            elif fault == "nets":
                bad["connectivity"]["terminals"] -= 1
            else:
                bad["coverage"]["counts"]["release"] -= 1
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                oe_preflight.validate(bad)
