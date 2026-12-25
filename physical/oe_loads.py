"""Repeat the V2 digital load sweep for the new register-to-port paths."""
from argparse import ArgumentParser
from hashlib import sha256
from itertools import product
import json
import math
import os
from pathlib import Path
import subprocess

from physical import loads, pin_windows as pw

check = loads.require


def read(path):
    return json.loads(path.read_text())


def validate(report, window, corners):
    check(report["harness_sha256"] == pw.digest(Path(__file__)) and
          report["checker_sha256"] == pw.digest(Path(loads.__file__)) and
          report["parser_sha256"] == pw.digest(Path(pw.__file__)) == window["checker_sha256"],
          "measurement code changed")
    for k in ("netlist_sha256", "spef_sha256", "constraints_sha256"):
        check(report[k] == window[k], "unrelated " + k)
    check(report["arrival_order"] == list(loads.KEYS) and report["skew_ps"] == list(loads.SKEWS_PS)
          and set(report["libraries"]) == set(pw.CORNERS), "load contract changed")
    rows = report["rows"]
    check([(r["corner"], r["data_ff"], r["enable_ff"]) for r in rows]
          == [(c, d, e) for c, (d, e) in product(pw.CORNERS, loads.PAIRS)], "partial load grid")
    for row in rows:
        c, d, e = row["corner"], row["data_ff"], row["enable_ff"]
        libs = report["libraries"][c]
        pin = window["corners"][c]
        check(libs["CELL_LIB"] == pin["cells_sha256"] and libs["SRAM_LIB"] == pin["sram_sha256"]
              and len(libs["IO_LIB"]) == 64, "wrong corner")
        check(row["script_sha256"] == sha256(loads.setup(c, d, e).encode()).hexdigest()
              and len(row["log_sha256"]) == 64 and type(row["violations"]) is int
              and row["violations"] >= 0 and all(math.isfinite(row[k]) for k in ("setup_ns", "hold_ns")),
              "invalid timing results")
        if d == e == 6:
            check(row["arrivals_ns"] == [[p["arrivals_ns"][k] for k in loads.KEYS] for p in pin["pins"]]
                  and all(abs(row[k]-v) < 0.00001 for k, v in corners["nom_"+c].items())
                  and loads.passes(row), "nominal load does not reproduce route")
    check(report["summary"] == loads.summary(rows), "load summary changed")


def run(root, work, pdk, window):
    final = root / "runs/wokwi/final"
    inputs = dict(NETLIST=final/"nl/tt_um_lanes.nl.v", SPEF=final/"spef/nom/tt_um_lanes.nom.spef",
                  SDC=root/"src/signoff.sdc")
    data = dict(harness_sha256=pw.digest(Path(__file__)), checker_sha256=pw.digest(Path(loads.__file__)),
                parser_sha256=pw.digest(Path(pw.__file__)), netlist_sha256=pw.digest(inputs["NETLIST"]),
                spef_sha256=pw.digest(inputs["SPEF"]), constraints_sha256=pw.digest(inputs["SDC"]),
                arrival_order=list(loads.KEYS), skew_ps=list(loads.SKEWS_PS), libraries={}, rows=[])
    work.mkdir(parents=True, exist_ok=False)
    lib = pdk / "libs.ref"
    for c, io in pw.CORNERS.items():
        libraries = dict(CELL_LIB=lib / f"sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{c}.lib",
                         IO_LIB=lib / f"sg13cmos5l_io/lib/sg13cmos5l_io_{io}.lib",
                         SRAM_LIB=lib / ("sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_"
                                         + c.replace("m40C", "m55C") + ".lib"))
        data["libraries"][c] = {k: pw.digest(v) for k, v in libraries.items()}
        env = dict(os.environ, **{k: str(v) for k, v in {**inputs, **libraries}.items()})
        for d, e in loads.PAIRS:
            script, log = (work/f"{c}_{d}_{e}.{ext}" for ext in ("tcl", "log"))
            script.write_text(loads.setup(c, d, e))
            with log.open("w") as output:
                subprocess.run(["sta", "-no_splash", "-exit", script], cwd=work, env=env,
                               stdout=output, stderr=subprocess.STDOUT, check=True, timeout=240)
            row = dict(corner=c, data_ff=d, enable_ff=e, script_sha256=pw.digest(script),
                       log_sha256=pw.digest(log), **loads.parse(log.read_text()))
            print(c, d, e, loads.bounds(row), row["violations"], flush=True)
            data["rows"].append(row)
    data["summary"] = loads.summary(data["rows"])
    validate(data, read(window), read(root/"check/route.json")["corners"])
    (work/"loads.json").write_text(json.dumps(data, indent=2)+"\n")


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("window", type=Path)
    ap.add_argument("work", type=Path)
    ap.add_argument("--pdk", type=Path, default=loads.PDK)
    args = ap.parse_args()
    run(args.root.resolve(), args.work.resolve(), args.pdk.resolve(), args.window.resolve())
