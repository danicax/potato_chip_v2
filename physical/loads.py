"""Measure and audit a port-capacitance sweep on one extracted block.

Run from the project root with python3 -m physical.loads FINISH NEW_DIRECTORY.
Each point uses a new STA process. Change both loads before reading the SPEF.
"""
import argparse
from hashlib import sha256
from itertools import product
import json
import math
import os
from pathlib import Path
import re
import subprocess

from physical import pin_windows as pw

ROOT = Path(__file__).resolve().parents[1]
PDK = Path.home() / "pdk/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l"
PAIRS = (*product((3, 6, 12), repeat=2), (24, 3), (48, 3), (3, 48), (48, 48), (192, 3), (384, 3))
SKEWS_PS = (0, 100, 250, 350, 500)
KEYS = ("on", "off", "early", "late")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def references():
    ref = ROOT / "evidence"
    window = json.loads((ref / "route-windows.json").read_text())["repaired"]
    route = json.loads((ref / "route.json").read_text())["repaired"]
    return window, route


def setup(corner, data_ff, oe_ff):
    cmds = [
        "set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um",
        f"define_corners nom_{corner}",
        *[f"read_liberty -corner nom_{corner} $::env({lib})" for lib in ("CELL_LIB", "IO_LIB", "SRAM_LIB")],
        "read_verilog $::env(NETLIST)", "link_design tt_um_lanes", "read_sdc $::env(SDC)",
    ]
    for bus, ff in (("out", data_ff), ("oe", oe_ff)):
        for i in range(7):
            cmds.append(f"set_load -pin_load {ff / 1000:.4f} [get_ports {{uio_{bus}[{i}]}}]")
    cmds += [
        "read_spef $::env(SPEF)", "report_worst_slack -max -digits 7",
        "report_worst_slack -min -digits 7",
        "report_check_types -max_slew -max_capacitance -max_fanout -violators -digits 7",
    ]
    for key, (_, query) in pw.queries().items():
        cmds.extend([f"puts {{@@PIN {key}}}", query])
    return "\n".join([*cmds, "exit", ""])


def parse(log):
    pins = pw.parse(log)
    header = log.split("@@PIN ", 1)[0]
    setup_ns, = re.findall(r"^worst slack max\s+(-?[\d.]+)$", header, re.M)
    hold_ns, = re.findall(r"^worst slack min\s+(-?[\d.]+)$", header, re.M)
    return dict(setup_ns=float(setup_ns), hold_ns=float(hold_ns),
                violations=header.count("(VIOLATED)"),
                # Index is the physical pin. Keep the unrounded inputs to every bound.
                arrivals_ns=[[pin["arrivals_ns"][k] for k in KEYS] for pin in pins])


def bounds(row):
    arrivals = row["arrivals_ns"]
    require(len(arrivals) == 7, "missing port")
    pins = []
    for values in arrivals:
        require(len(values) == 4 and all(0 < x < pw.PERIOD for x in values), "invalid launch times")
        pins.append(pw.margins(dict(zip(KEYS, values))))
    i = min(range(7), key=lambda n: pins[n]["turn_on_ns"])
    return dict(turn_on_ns=pins[i]["turn_on_ns"], pin=i,
                held_release_ns=min(p["release_if_held_one_cycle_ns"] for p in pins),
                same_edge_ns=min(p["release_same_edge_ns"] for p in pins))


def passes(row, skew_ps=0):
    """Worst relative delay can consume either the turn-on or release allowance."""
    require(math.isfinite(skew_ps) and skew_ps >= 0, "invalid skew")
    margins = bounds(row)
    return (row["violations"] == 0 and min(row["setup_ns"], row["hold_ns"]) > 0
            and min(margins["turn_on_ns"], margins["held_release_ns"]) > skew_ps / 1000)


def summary(rows):
    out = []
    for d, e in PAIRS:
        points = [r for r in rows if (r["data_ff"], r["enable_ff"]) == (d, e)]
        worst = min(points, key=lambda r: bounds(r)["turn_on_ns"])
        out.append(dict(data_ff=d, enable_ff=e, corner=worst["corner"], pin=bounds(worst)["pin"],
                        turn_on_ns=bounds(worst)["turn_on_ns"],
                        held_release_ns=min(bounds(r)["held_release_ns"] for r in points),
                        violations=sum(r["violations"] for r in points),
                        passing_skew_ps=[s for s in SKEWS_PS if all(passes(r, s) for r in points)]))
    return out


def validate(report):
    window, route = references()
    require(report["checker_sha256"] == pw.digest(Path(__file__)) and
            report["parser_sha256"] == pw.digest(Path(pw.__file__)) == window["checker_sha256"],
            "changed measurement code")
    require(report["namespace"] == "digital block ports" and report["arrival_order"] == list(KEYS)
            and report["skew_ps"] == list(SKEWS_PS), "wrong timing assumptions")
    for key in ("netlist_sha256", "spef_sha256", "constraints_sha256"):
        require(report[key] == window[key], "wrong " + key)
    require(set(report["libraries"]) == set(pw.CORNERS), "wrong libraries")
    for c, lib in report["libraries"].items():
        require(len(lib) == 3 and all(re.fullmatch("[a-f0-9]{64}", v) for v in lib.values())
                and lib["CELL_LIB"] == window["corners"][c]["cells_sha256"]
                and lib["SRAM_LIB"] == window["corners"][c]["sram_sha256"], "library mismatch")
    rows = report["rows"]
    require([(r["corner"], r["data_ff"], r["enable_ff"]) for r in rows] ==
            [(c, d, e) for c in pw.CORNERS for d, e in PAIRS], "incomplete load sweep")
    for row in rows:
        c, d, e = row["corner"], row["data_ff"], row["enable_ff"]
        require(row["script_sha256"] == sha256(setup(c, d, e).encode()).hexdigest()
                and re.fullmatch("[a-f0-9]{64}", row["log_sha256"]), "wrong experiment")
        require(all(math.isfinite(row[k]) for k in ("setup_ns", "hold_ns"))
                and type(row["violations"]) is int and row["violations"] >= 0, "bad STA summary")
        if (d, e) == (6, 6):
            expected = window["corners"][c]["pins"]
            require(passes(row) and row["arrivals_ns"] == [[p["arrivals_ns"][k] for k in KEYS]
                    for p in expected], "nominal point disagrees with route")
            slacks = route["corners"]["nom_" + c]
            require(all(abs(row[k] - v) < 0.00001 for k, v in slacks.items()), "nominal slack changed")
    require(report["summary"] == summary(rows), "inconsistent load summary")
    require(any(not passes(r) for r in rows), "stress control failed to expose a limit")


def run(base, work, pdk):
    final = base / "runs/wokwi/final"
    paths = dict(NETLIST=final / "nl/tt_um_lanes.nl.v", SPEF=final / "spef/nom/tt_um_lanes.nom.spef",
                 SDC=base / "src/signoff.sdc")
    report = dict(netlist_sha256=pw.digest(paths["NETLIST"]), spef_sha256=pw.digest(paths["SPEF"]),
                  constraints_sha256=pw.digest(paths["SDC"]), checker_sha256=pw.digest(Path(__file__)),
                  parser_sha256=pw.digest(Path(pw.__file__)), namespace="digital block ports",
                  arrival_order=list(KEYS), skew_ps=list(SKEWS_PS), libraries={}, rows=[])
    work.mkdir(parents=True, exist_ok=False)
    lib = pdk / "libs.ref"
    for c, io in pw.CORNERS.items():
        libraries = dict(CELL_LIB=lib / f"sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{c}.lib",
                         IO_LIB=lib / f"sg13cmos5l_io/lib/sg13cmos5l_io_{io}.lib",
                         SRAM_LIB=lib / ("sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_"
                                         + c.replace("m40C", "m55C") + ".lib"))
        report["libraries"][c] = {k: pw.digest(p) for k, p in libraries.items()}
        env = dict(os.environ, **{k: str(p) for k, p in {**paths, **libraries}.items()})
        for d, e in PAIRS:
            script, log = (work / f"{c}_{d}_{e}.{suffix}" for suffix in ("tcl", "log"))
            script.write_text(setup(c, d, e))
            with log.open("w") as output:
                subprocess.run(["sta", "-no_splash", "-exit", script], cwd=work, env=env,
                               stdout=output, stderr=subprocess.STDOUT, check=True, timeout=240)
            row = dict(corner=c, data_ff=d, enable_ff=e, script_sha256=pw.digest(script),
                       log_sha256=pw.digest(log), **parse(log.read_text()))
            print(c, d, e, bounds(row), row["violations"], flush=True)
            report["rows"].append(row)
    report["summary"] = summary(report["rows"])
    validate(report)
    (work / "loads.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("route", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--pdk", type=Path, default=PDK)
    args = cli.parse_args()
    run(args.route.resolve(), args.output.resolve(), args.pdk.resolve())
