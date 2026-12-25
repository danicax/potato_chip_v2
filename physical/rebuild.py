"""Compare one fresh rebuild with the archived clean-source route and its ECO.

Usage: python3 -m physical.rebuild REFERENCE REFERENCE_ECO FRESH FRESH_ECO
Pass the ECO directory containing finish/ and final-pins/windows/windows.json.
The two pairs must be distinct. A successful replay still does not qualify
the original design for submission. See the forced-release counterexample.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
import struct

from physical import verify_route as vr, pin_windows as pw, release
from v2 import gate_matrix
from v2.physical import ROOT, digest
from v2.report import need, read

COMMIT = "f7bc911e72bed46bbaba5fa4162b003b23f6f286"
SOURCE = "989ab3caf5eadeff699cac33ea6991fa05fceb93e0ff54659e35a368f2daa838"
ROUTED = "9ae27027cd02595e28310e84bd95eb689d11a9b7268896953bb7b1c9f650e269"
REPAIRED = "64f3de264b667a9caafcb0e4f26eed7c1e45b717b291ce8142d61fe7e80dbe8d"
STEPS = (21, 22, 28, 29, 33, 35, 36, 38, 40, 42, 45, 47)
FLAT = {"nl": "nl/tt_um_lanes.nl.v", "lef": "lef/tt_um_lanes.lef",
        "def": "def/tt_um_lanes.def", "odb": "odb/tt_um_lanes.odb"}
DATED = {"gds": "gds/tt_um_lanes.gds", "spef": "spef/nom/tt_um_lanes.nom.spef",
         **{corner: f"sdf/{corner}/tt_um_lanes__{corner}.sdf" for corner in vr.CORNERS}}


def canonical(data, kind):
    """Mask only dates. Preserve layer, structure, placement and timing data."""
    if kind == "gds":
        raw = bytearray(data)
        pos = libraries = structures = 0
        while pos < len(raw):
            need(pos + 4 <= len(raw), "truncated GDS header")
            size, record, dtype = struct.unpack_from(">HBB", raw, pos)
            need(size >= 4 and size % 2 == 0 and pos + size <= len(raw), "bad GDS record")
            if record in (0x01, 0x05):  # BGNLIB, BGNSTR
                need(size == 28 and dtype == 2, "invalid GDS dates")
                raw[pos+4:pos+28] = bytes(24)
                libraries += record == 1
                structures += record == 5
            pos += size
        need(libraries == 1 and structures > 0 and raw[-4:] == b"\x00\x04\x04\x00", "incomplete GDS")
        return sha256(raw).hexdigest()
    if kind == "spef":
        pattern = rb'^\*DATE "[^"\n]*"$'
    elif kind in vr.CORNERS:
        pattern = rb'^ \(DATE "[^"\n]*"\)$'
    else:
        raise ValueError("unsupported normalization")
    body, n = re.subn(pattern, b"<date>", data, flags=re.M)
    need(n == 1, "missing or duplicate date")
    return sha256(body).hexdigest()


def dates(first, second, kind):
    need(not first.samefile(second), "shared layout input")
    a, b = first.read_bytes(), second.read_bytes()
    ha, hb = canonical(a, kind), canonical(b, kind)
    need(ha == hb, f"content changed beyond dates in {kind}")
    return dict(reference=sha256(a).hexdigest(), rebuild=sha256(b).hexdigest(), common=ha)


def exact(a, b):
    need(not a.samefile(b), "shared input " + a.name)
    first, second = digest(a), digest(b)
    need(first == second, f"mismatch in {a.name}")
    return first


def manifest(base):
    path = base / "source.sha256"
    need(digest(path) == SOURCE, "wrong bundle")
    for line in path.read_text().splitlines():
        key, name = line.split("  ", 1)
        need(key == digest(base / name), "modified source " + name)


def check_layout(base, ref, repaired):
    manifest(base)
    f = base / "runs/wokwi/final"
    metrics = json.loads((f / "metrics.json").read_text())
    try:
        result = vr.verify(base)
    except ValueError as error:
        if repaired or str(error) != "design__max_slew_violation__count":
            raise
        result = None
    need(bool(result) == repaired, "wrong control status")
    need({k: metrics[k] for k in vr.COUNTS} == ref["counts"], "different violation counts")
    need(metrics["design__die__bbox"] == ref["die"] and
         metrics["design__instance__count__class:macro"] == ref["macros"], "different footprint")
    for corner, slack in ref["corners"].items():
        for edge in ("setup", "hold"):
            need(metrics[f"timing__{edge}__ws__corner:{corner}"] == slack[edge + "_ns"], "different timing")
    return f


def stages(a, b):
    out = {}
    for step in STEPS:
        x, = (a / "runs/wokwi").glob(f"{step}-*/tt_um_lanes.odb")
        out[str(step)] = exact(x, b / x.relative_to(a))
    need(out["47"] == ROUTED, "do not reuse the ECO on a different placement")
    return out


def compare(a, b, key):
    ref = read("route")[key]
    x, y = [check_layout(base, ref, key == "repaired") for base in (a, b)]
    plain = {name: exact(x / namepath, y / namepath) for name, namepath in FLAT.items()}
    dated = {name: dates(x / namepath, y / namepath, name) for name, namepath in DATED.items()}
    return dict(exact=plain, dated=dated, counts=ref["counts"], corners=ref["corners"],
                prechecks=len(ref["prechecks"]))


def run(archive, original_eco, fresh, fresh_eco):
    need(not archive.samefile(fresh) and not original_eco.samefile(fresh_eco), "not a fresh build")
    for name in ("run.sh", "finish.sh", "repair.tcl"):
        need(exact(original_eco / name, fresh_eco / name) == digest(ROOT / "physical/eco" / name),
             "different ECO files")
    out = dict(commit=COMMIT, manifest=SOURCE, checker=digest(Path(__file__)),
               level="clean source rebuild on same VM", silicon=False, stages=stages(archive, fresh),
               eco_odb=exact(original_eco / "rerouted.odb", fresh_eco / "rerouted.odb"),
               original=compare(archive, fresh, "original"),
               repaired=compare(original_eco / "finish", fresh_eco / "finish", "repaired"))
    windows = json.loads((fresh_eco / "final-pins/windows/windows.json").read_text())
    ref = read("route-windows")["repaired"]
    need(windows["spef_sha256"] == out["repaired"]["dated"]["spef"]["rebuild"] and
         windows["netlist_sha256"] == out["repaired"]["exact"]["nl"] and
         windows["checker_sha256"] == digest(Path(pw.__file__)) and
         windows["constraints_sha256"] == ref["constraints_sha256"], "wrong pin inputs")
    need(set(windows["corners"]) == set(pw.CORNERS), "incomplete windows")
    for corner, value in windows["corners"].items():
        for name in ("pins", "by_launch", "cells_sha256", "sram_sha256"):
            need(value[name] == ref["corners"][corner][name], "different pin timing")
    out["pin_reference"] = digest(ROOT / "evidence/route-windows.json")
    out["gates"] = gate_matrix.replay(fresh_eco / "finish/runs/wokwi/final" / FLAT["nl"],
                                      "zero-delay final gate replay, behavioral SRAM")
    # Repeat the between-edge test as well as the zero-delay gate replay.
    # The SDF date field is the only permitted difference in these inputs.
    pulse = release.run(fresh_eco / "finish/runs/wokwi/final", ROOT / "build/rebuilt-release")
    reference = read("release")
    for trial, old in zip(pulse["rows"], reference["rows"]):
        dated = out["repaired"]["dated"]["nom_" + trial["corner"]]
        need(dated["rebuild"] == trial["sdf_sha256"] and dated["reference"] == old["sdf_sha256"],
             "release replay used a different delay file")
        need({k:v for k,v in trial.items() if k != "sdf_sha256"} ==
             {k:v for k,v in old.items() if k != "sdf_sha256"}, "different release waveforms")
    out["release"] = dict(summary=pulse["summary"], traces=[r["trace_sha256"] for r in pulse["rows"]])
    validate(out)
    return out


def validate(report):
    need(report["commit"] == COMMIT and report["manifest"] == SOURCE
         and report["checker"] == digest(Path(__file__)) and report["silicon"] is False
         and report["level"] == "clean source rebuild on same VM", "rebuild provenance")
    need(set(report["stages"]) == {str(k) for k in STEPS} and report["stages"]["47"] == ROUTED
         and report["eco_odb"] == REPAIRED, "changed repair input")
    ref = read("route")
    need(report["gates"] == ref["repaired"]["gates"] and
         report["pin_reference"] == digest(ROOT / "evidence/route-windows.json"), "missing replay")
    adverse = read("release")
    need(report["release"] == dict(summary=adverse["summary"],
         traces=[r["trace_sha256"] for r in adverse["rows"]]), "changed release counterexample")
    for key in ("original", "repaired"):
        result, baseline = report[key], ref[key]
        hashes = baseline["hashes"]
        need(result["counts"] == baseline["counts"] and result["prechecks"] == 10
             and result["corners"] == baseline["corners"], "unreproduced layout checks")
        need(set(result["exact"]) == set(FLAT) and set(result["dated"]) == set(DATED)
             and result["exact"]["nl"] == hashes["nl"] and result["exact"]["lef"] == hashes["lef"]
             and result["dated"]["gds"]["reference"] == hashes["gds"]
             and result["dated"]["spef"]["reference"] == read("route-windows")[key]["spef_sha256"],
             "wrong layout artifacts")
        for row in result["dated"].values():
            need(set(row) == {"reference", "rebuild", "common"} and
                 all(re.fullmatch("[a-f0-9]{64}", h) for h in row.values()), "missing comparison")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for arg in ("archive", "original_eco", "fresh", "fresh_eco"):
        cli.add_argument(arg, type=Path)
    args = cli.parse_args()
    result = run(*(p.resolve() for p in vars(args).values()))
    (ROOT / "build/rebuild.json").write_text(json.dumps(result, indent=2) + "\n")
    print("All layout and replay comparisons passed.")
