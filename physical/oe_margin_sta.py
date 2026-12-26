"""Run independent, read-only OpenSTA stress tests on a registered G3 layout.

Use a fresh process per PVT corner and early/late derate. The signoff file
is read without editing. Stress overrides exist only in the running process.
"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess

from physical import loads, pin_windows as pw

# In basis points. 500 means early 0.95, late 1.05.
DERATES = (500, 600, 750, 1000)
# Repeat 250 at the end to detect sticky settings or stale timing caches.
GRID = (250, 275, 286, 287, 300, 310, 350, 555, 556, 600, 250)
EDGES = {"hold": "min", "setup": "max"}


def sequence(bp):
    return GRID if bp == 500 else (250, 300, 250)


def script(corner, bp):
    lines = [
        "set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um",
        f"define_corners nom_{corner}",
        *[f"read_liberty -corner nom_{corner} $::env({name})" for name in ("CELL_LIB", "IO_LIB", "SRAM_LIB")],
        "read_verilog $::env(NETLIST)", "link_design tt_um_lanes", "read_sdc $::env(SDC)",
    ]
    if bp != 500:
        lines += [f"set_timing_derate -early {1-bp/10000:.4f}", f"set_timing_derate -late {1+bp/10000:.4f}"]
    lines += ["read_spef $::env(SPEF)"]
    for idx, ps in enumerate(sequence(bp)):
        lines += [f'puts "@@POINT {idx} {bp} {ps}"']
        # First report uses the clock uncertainty from the unmodified SDC.
        if idx:
            lines += [f"set_clock_uncertainty {ps/1000:.4f} [get_clocks clk]"]
        for edge, delay in EDGES.items():
            lines += [f'puts "@@EDGE {edge}"', f"report_worst_slack -{delay} -digits 7",
                      f"report_tns -{delay} -digits 7",
                      f"report_checks -path_delay {delay} -group_path_count 10000 -endpoint_path_count 1 "
                      "-sort_by_slack -format summary -no_line_splits -digits 7"]
    return "\n".join([*lines, 'puts "@@DONE"', "exit", ""])


def run(finish, out, pdk):
    out.mkdir(parents=True, exist_ok=False)
    final = finish/"runs/wokwi/final"
    inputs = dict(NETLIST=final/"nl/tt_um_lanes.nl.v", SDC=finish/"src/signoff.sdc",
                  SPEF=final/"spef/nom/tt_um_lanes.nom.spef")
    record = dict(source=pw.digest(Path(__file__)), inputs={k: pw.digest(p) for k, p in inputs.items()},
                  libraries={}, runs={})
    lib = pdk/"libs.ref"
    for corner, io in pw.CORNERS.items():
        libs = dict(CELL_LIB=lib/f"sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{corner}.lib",
                    IO_LIB=lib/f"sg13cmos5l_io/lib/sg13cmos5l_io_{io}.lib",
                    SRAM_LIB=lib/("sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_"
                                  + corner.replace("m40C", "m55C")+".lib"))
        record["libraries"][corner] = {k: pw.digest(p) for k, p in libs.items()}
        env = dict(os.environ, **{k: str(p) for k, p in {**inputs, **libs}.items()})
        for bp in DERATES:
            key = f"{corner}_{bp}"
            src, log = (out/(key+suffix) for suffix in (".tcl", ".log"))
            src.write_text(script(corner, bp))
            with log.open("w") as stdout:
                subprocess.run(["sta", "-no_splash", "-exit", src], cwd=out, env=env, stdout=stdout,
                               stderr=subprocess.STDOUT, timeout=600, check=True)
            record["runs"][key] = dict(script=pw.digest(src), log=pw.digest(log))
            print(key, [line for line in log.read_text().splitlines() if line.startswith("worst slack")][:2],
                  flush=True)
    loads.require(record["inputs"] == {k: pw.digest(p) for k, p in inputs.items()}, "STA inputs changed")
    (out/"inputs.json").write_text(json.dumps(record, indent=2)+"\n")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("finish", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--pdk", default=loads.PDK, type=Path)
    args = cli.parse_args()
    run(args.finish.resolve(), args.out.resolve(), args.pdk.resolve())
