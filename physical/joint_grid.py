"""Measure smaller delay-variation steps on either side of the two timing limits."""
from argparse import ArgumentParser
import json
import math
import os
from pathlib import Path
import re
import subprocess

from physical import loads, margins, oe_margin_sta as sta, pin_windows as pw
from physical.loads import require

# Additional variation in basis points. Standard runs already cover 500 and 600.
POINTS = (505, 510, 605, 610, 615, 620)


def run(finish, directory, pdk):
    directory.mkdir(parents=True, exist_ok=False)
    final = finish/"runs/wokwi/final"
    files = dict(NETLIST=final/"nl/tt_um_lanes.nl.v", SPEF=final/"spef/nom/tt_um_lanes.nom.spef",
                 SDC=finish/"src/signoff.sdc")
    def hashes(paths):
        return {k: pw.digest(path) for k, path in paths.items()}
    data = dict(driver=pw.digest(Path(__file__)), source=pw.digest(Path(sta.__file__)),
                inputs=hashes(files), libraries={}, runs={})
    lib = pdk/"libs.ref"
    for corner, io in pw.CORNERS.items():
        libraries = dict(CELL_LIB=lib/f"sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{corner}.lib",
                         IO_LIB=lib/f"sg13cmos5l_io/lib/sg13cmos5l_io_{io}.lib",
                         SRAM_LIB=lib/"sg13cmos5l_sram/lib"/("RM_IHPSG13_1P_256x32_c2_bm_bist_"
                                                             +corner.replace("m40C", "m55C")+".lib"))
        data["libraries"][corner] = hashes(libraries)
        env = dict(os.environ, **{k: str(v) for k, v in {**files, **libraries}.items()})
        for bp in POINTS:
            key = f"{corner}_{bp}"
            src, log = directory/(key+".tcl"), directory/(key+".log")
            src.write_text(sta.script(corner, bp))
            with log.open("w") as out:
                subprocess.run(["sta", "-no_splash", "-exit", src], env=env, cwd=directory,
                               stdout=out, stderr=subprocess.STDOUT, check=True, timeout=600)
            data["runs"][key] = dict(script=pw.digest(src), log=pw.digest(log))
            print(key, flush=True)
        require(data["libraries"][corner] == hashes(libraries), "library changed during run")
    require(hashes(files) == data["inputs"], "timing inputs changed")
    (directory/"inputs.json").write_text(json.dumps(data, indent=2)+"\n")


def validate(data, stress):
    require(data["driver"] == pw.digest(Path(__file__)) and data["source"] == stress["source"]
            and data["inputs"] == stress["inputs"] and data["libraries"] == stress["libraries"]
            and data["endpoint_sha256"] == stress["endpoint_sha256"] and data["endpoint_count"] == 3333
            and set(data["runs"]) == {f"{c}_{bp}" for c in pw.CORNERS for bp in POINTS}, "mixed variation grid")
    for corner in pw.CORNERS:
        for bp in POINTS:
            measurement = data["runs"][f"{corner}_{bp}"]
            require(measurement["script"] == margins.sha(sta.script(corner, bp))
                    and re.fullmatch(r"[a-f0-9]{64}", measurement["log"])
                    and measurement["return_to_baseline"] is True and
                    [r["uncertainty_ps"] for r in measurement["rows"]] == [250, 300], "incomplete variation run")
            for edge in sta.EDGES:
                first, last = [r[edge] for r in measurement["rows"]]
                require(abs(first["worst_ns"] - last["worst_ns"] - 0.050) < 0.000020
                        and first["violations"] <= last["violations"], "uncertainty did not take effect")
                for r in (first, last):
                    n, ws, total = r["violations"], r["worst_ns"], r["tns_ns"]
                    require(type(n) is int and 0 <= n <= 3333 and math.isfinite(ws) and math.isfinite(total)
                            and r["start"] and r["end"] and (n > 0) == (ws < 0)
                            and (total == 0 if not n else ws*n-0.0001 <= total <= ws+0.000001),
                            "inconsistent stress result")
        # Every larger variation must make the worst path no better. Include
        # both independently measured neighboring controls in this comparison.
        for ps in (250, 300):
            for edge in sta.EDGES:
                rows = [margins.point(data if bp in POINTS else stress, corner, ps, bp)[edge]
                        for bp in sorted((*POINTS, 500, 600, 750))]
                require(all(b["worst_ns"] < a["worst_ns"] and b["violations"] >= a["violations"]
                            for a, b in zip(rows, rows[1:])), "non-monotonic delay stress")


def collect(raw, stress):
    data = margins.read(raw/"inputs.json")
    for key, item in data["runs"].items():
        log, script = raw/(key+".log"), raw/(key+".tcl")
        require(item["log"] == pw.digest(log) and item["script"] == pw.digest(script), "changed raw report")
        rows, names = margins.parse(log.read_text(), int(key.rsplit("_", 1)[1]))
        ids = names["hold"]
        require(ids == names["setup"] and margins.sha("\n".join(sorted(ids))+"\n") == stress["endpoint_sha256"],
                "changed endpoint coverage")
        item.update(rows=rows, return_to_baseline=True)
    data.update(endpoint_count=stress["endpoint_count"], endpoint_sha256=stress["endpoint_sha256"])
    validate(data, stress)
    return data


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("finish", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--pdk", type=Path, default=loads.PDK)
    args = cli.parse_args()
    run(args.finish.resolve(), args.out.resolve(), args.pdk.resolve())
