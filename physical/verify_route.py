"""Audit the raw Tiny Tapeout output in a staged V2 build directory."""
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from xml.etree import ElementTree

CORNERS = ("nom_fast_1p32V_m40C", "nom_slow_1p08V_125C", "nom_typ_1p20V_25C")
CHECKS = {"KLayout pin label overlapping drawing", "KLayout SG13CMOS5L DRC", "KLayout zero area",
          "KLayout Checks", "Pin check", "Boundary check", "Layer check", "Cell name check",
          "Analog pin check", "Verilog syntax check"}
COUNTS = """design__max_slew_violation__count design__max_cap_violation__count
design__max_fanout_violation__count timing__setup_vio__count timing__hold_vio__count
timing__unannotated_net_filtered__count design__disconnected_pin__count route__drc_errors
route__antenna_violation__count design__lvs_error__count magic__illegal_overlap__count
design__lint_error__count design__instance_unmapped__count synthesis__check_error__count""".split()


def need(ok, message):
    if not ok:
        raise ValueError(message)


def metrics(data, groups):
    need(data["design__instance__count__class:macro"] == groups, "wrong SRAM count")
    need(data["design__die__bbox"] == "0.0 0.0 1724.16 710.64", "expected 8x4 die")
    for key in COUNTS:
        need(data[key] == 0, key)
    result = {}
    for corner in CORNERS:
        suffix = "__corner:" + corner
        result[corner] = {}
        for edge in ("setup", "hold"):
            ws = data[f"timing__{edge}__ws" + suffix]
            need(math.isfinite(ws) and ws > 0, f"{corner} {edge} slack")
            need(data[f"timing__{edge}_vio__count" + suffix] == 0, f"{corner} {edge} violations")
            result[corner][edge + "_ns"] = ws
    return result


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def commands(path):
    return [s for s in path.read_text().splitlines() if s.strip() and not s.startswith("#")]


def verify(root):
    run, checks = root / "runs/wokwi", root / "check"
    final = run / "final"
    variant = json.loads((root / "variant.json").read_text())
    need(digest(root / "src/project.sv") == variant["rtl_sha256"], "project mismatch")
    results = ElementTree.parse(checks / "precheck.xml").findall(".//testcase")
    need(len(results) == len(CHECKS) and {r.get("name") for r in results} == CHECKS
         and all(len(r) == 0 for r in results), "missing, failed or skipped precheck")
    need("Precheck passed for " in (checks / "precheck.log").read_text().strip().splitlines()[-1],
         "precheck did not succeed")
    grid = (checks / "final-grid.log").read_text()
    for rail in ("VPWR", "VGND"):
        need(f"All shapes on net {rail} are connected." in grid, f"{rail} disconnected")
    hashes = {}
    for kind, suffix in (("gds", "gds"), ("lef", "lef"), ("nl", "nl.v")):
        path = final / kind / f"tt_um_lanes.{suffix}"
        hashes[kind] = digest(path)
        need(hashes[kind] == digest(checks / f"tt_um_lanes.{path.suffix[1:]}"), "precheck input mismatch")
    lvs, = run.glob("*-netgen-lvs/netgen-lvs.log")
    need("Circuits match uniquely." in lvs.read_text(), "LVS")
    report, = run.glob("*-misc-reportmanufacturability/manufacturability.rpt")
    need("* Antenna\nPassed" in report.read_text(), "antenna")
    for corner in CORNERS:
        sdc, = run.glob(f"*-openroad-stapostpnr/{corner}/resolved.sdc")
        need(commands(sdc) == commands(root / "src/signoff.sdc"), f"{corner} signoff constraints")
        log = (sdc.parent / "sta.log").read_text()
        need(re.search(r"^\+ read_sdc .*/src/signoff\.sdc$", log, re.M)
             and "read_spef " in log and "c2_bm_bist_" in log, f"{corner} missing STA inputs")
    return dict(variant=variant, hashes=hashes, prechecks=len(results),
                corners=metrics(json.loads((final / "metrics.json").read_text()), variant["groups"]),
                level="routed checks", pending=["data/enable ordering", "gate replay", "independent rebuild"])


if __name__ == "__main__":
    print(json.dumps(verify(Path.cwd()), indent=2))
