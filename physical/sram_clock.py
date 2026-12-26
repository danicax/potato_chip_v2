"""Extracted clock sensitivity. Only change the period in disposable SDC copies."""
from argparse import ArgumentParser
from pathlib import Path
import json
import math
import os
import subprocess

from physical import loads, margins, oe_margin_sta as sta, pin_windows as pw
from physical.loads import require
from v2.physical import ROOT, digest, once

MHZ = (48, 49, 50, 51, 52, 53, 54, 56, 60)
REFERENCE = ROOT/"physical/src/signoff.sdc"


def constraints(mhz):
    require(mhz in MHZ, "unsupported clock trial")
    # Reproduce the exact 48 MHz release SDC, including its 20.8330 ns period.
    return once(REFERENCE.read_text(), "-period 20.8330 ", f"-period {period(mhz):.4f} ")


def period(mhz):
    return 20.833 if mhz == 48 else round(1000/mhz, 4)


def script(corner):
    prefix, _ = sta.script(corner, 500).split('puts "@@POINT 1 ', 1)
    return prefix + 'puts "@@DONE"\nexit\n'


def run(finish, out, pdk):
    out.mkdir(exist_ok=False, parents=True)
    final = finish/"runs/wokwi/final"
    files = dict(NETLIST=final/"nl/tt_um_lanes.nl.v", SPEF=final/"spef/nom/tt_um_lanes.nom.spef",
                 SDC=finish/"src/signoff.sdc")
    require(files["SDC"].read_text() == constraints(48), "different signoff constraints")
    def hashes(paths):
        return {k: digest(p) for k, p in paths.items()}
    report = dict(driver=digest(Path(__file__)), inputs=hashes(files), libraries={}, runs={})
    lib = pdk/"libs.ref"
    for c, io in pw.CORNERS.items():
        libs = dict(CELL_LIB=lib/f"sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{c}.lib",
                    IO_LIB=lib/f"sg13cmos5l_io/lib/sg13cmos5l_io_{io}.lib",
                    SRAM_LIB=lib/"sg13cmos5l_sram/lib"/("RM_IHPSG13_1P_256x32_c2_bm_bist_"
                                                        + c.replace("m40C", "m55C") + ".lib"))
        report["libraries"][c] = hashes(libs)
        tcl = out/(c+".tcl")
        tcl.write_text(script(c))
        for rate in MHZ:
            key = f"{c}_{rate}"
            cfg, log = out/f"{rate}.sdc", out/(key+".log")
            cfg.write_text(constraints(rate))
            env = dict(os.environ, **{k: str(v) for k, v in dict(files, **libs, SDC=cfg).items()})
            with log.open("w") as stdout:
                subprocess.run(["sta", "-no_splash", "-exit", tcl], cwd=out, env=env,
                               stdout=stdout, stderr=subprocess.STDOUT, check=True, timeout=600)
            report["runs"][key] = dict(log=digest(log), script=digest(tcl), sdc=digest(cfg))
            print(key, flush=True)
        require(hashes(libs) == report["libraries"][c], "library changed during clock sweep")
    require(hashes(files) == report["inputs"], "clock inputs changed during run")
    (out/"inputs.json").write_text(json.dumps(report, indent=2)+"\n")


def parse(text):
    require(text.startswith("@@POINT 0 500 250\n@@EDGE hold\n") and text.endswith("@@DONE\n"),
            "partial clock measurement")
    _, a, b = text[:-len("@@DONE\n")].split("@@EDGE ")
    rows, names = {}, {}
    for (edge, which), block in zip(sta.EDGES.items(), (a, b)):
        label, body = block.split("\n", 1)
        require(label == edge, "wrong clock measurement")
        paths, rows[edge] = margins.endpoints(body, which)
        names[edge] = margins.sha("\n".join(sorted(paths))+"\n")
    require(names["setup"] == names["hold"], "missing endpoints")
    return rows, names["hold"]


def validate(data, timing):
    require(data["driver"] == digest(Path(__file__)) and data["inputs"] == timing["inputs"]
            and data["libraries"] == timing["libraries"] and set(data["runs"]) ==
            {f"{c}_{r}" for c in pw.CORNERS for r in MHZ}, "different clock inputs")
    for c in pw.CORNERS:
        anchor = margins.point(timing, c, 250)
        last = 0
        for rate in MHZ:
            row = data["runs"][f"{c}_{rate}"]
            s = row["setup"]
            require(row["script"] == margins.sha(script(c)) and row["sdc"] == margins.sha(constraints(rate))
                    and row["endpoint_sha256"] == timing["endpoint_sha256"] and len(bytes.fromhex(row["log"])) == 32
                    and row["hold"] == anchor["hold"] and (rate != 48 or s == anchor["setup"]),
                    "clock grid differs from the reference conditions")
            n, slack, total = s["violations"], s["worst_ns"], s["tns_ns"]
            require(type(n) is int and last <= n <= 3333 and s["start"] and s["end"]
                    and abs(slack-anchor["setup"]["worst_ns"]-period(rate)+period(48)) < 0.000020
                    and math.isfinite(total) and (n > 0) == (slack < 0)
                    and (total == 0 if not n else slack*n-0.0001 <= total <= slack+0.000001),
                    "inconsistent period or endpoint count")
            last = n


def collect(raw, timing):
    report = margins.read(raw/"inputs.json")
    for key, item in report["runs"].items():
        c, r = key.rsplit("_", 1)
        path = raw/(key+".log")
        require(digest(path) == item["log"] and digest(raw/(c+".tcl")) == item["script"]
                and digest(raw/(r+".sdc")) == item["sdc"], "modified clock run")
        row, endpoints = parse(path.read_text())
        item.update(row, endpoint_sha256=endpoints)
    validate(report, timing)
    return report


def worst(report, rate):
    return min((report["runs"][f"{c}_{rate}"]["setup"] for c in pw.CORNERS), key=lambda r: r["worst_ns"])


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("finish", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--pdk", default=loads.PDK, type=Path)
    args = cli.parse_args()
    run(args.finish.resolve(), args.out.resolve(), args.pdk.resolve())
