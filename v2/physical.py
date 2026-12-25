"""Full-chip IHP area sweep and fresh Tiny Tapeout build inputs.

The sweep measures the same fixed-parameter RTL as the layout project.
Modelled SRAM footprints are added separately from the Yosys cell area.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "physical"
WORK = ROOT / "build" / "physical"
TOP = "tt_um_lanes"
CELL = "RM_IHPSG13_1P_256x32_c2_bm_bist"
FOOTPRINT = 416.64 * 118.78  # LEF microns, per IHP SRAM macro
NAMES = ("fused", "lean", "mirror", "extended")
V1 = "s13"
LIB = Path(os.environ.get("V2_LIB", ROOT / ".tools/sg13cmos5l_typ.lib")).resolve()


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def once(text, before, after):
    if text.count(before) != 1:
        raise ValueError(f"unexpected source for {before!r}, review packaging")
    return text.replace(before, after)


def fixed_rtl(name, groups):
    """Give the PDN step stable top-level macro names, retaining port wiring."""
    if name not in (V1, *NAMES) or groups not in (1, 2, 3):
        raise ValueError("unknown architecture or group count")
    src = ROOT / ("chip" if name == V1 else "v2") / "rtl"
    top = (src / "tt_lanes.sv").read_text()
    top = once(top, "parameter integer GROUPS = 3", f"parameter integer GROUPS = {groups}")
    if name != V1:
        top = once(top, "parameter integer VARIANT = 3", f"parameter integer VARIANT = {NAMES.index(name)}")
    # Surface the physical macro directly. Refuse to run on a new port map
    # until its data masks and clock polarity have been checked again.
    base = (ROOT / "chip/rtl/tt_lanes.sv").read_text()
    if top.split("module lane_memory (")[-1] != base.split("module lane_memory (")[-1]:
        raise ValueError("lane_memory changed")
    top, _ = top.split("// 256 words of 32 bits.")
    anchor = "    for (genvar g = 0; g < GROUPS; g = g + 1) begin : groups"
    mem = """    wire [GROUPS-1:0] ram_write;
    wire [7:0] ram_addr [0:GROUPS-1];
    wire [31:0] ram_din [0:GROUPS-1], ram_dout [0:GROUPS-1], ram_mask [0:GROUPS-1];
"""
    for i in range(groups):
        mem += f"""    {CELL} sram{i} (
        .A_CLK(clk), .A_MEN(1'b1), .A_WEN(ram_write[{i}]), .A_REN(!ram_write[{i}]),
        .A_ADDR(ram_addr[{i}]), .A_DIN(ram_din[{i}]), .A_DLY(1'b1), .A_DOUT(ram_dout[{i}]), .A_BM(ram_mask[{i}]),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
        .A_BIST_ADDR(8'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
"""
    top = once(top, anchor, mem + anchor)
    original = re.search(r"lane_memory memory\(.*?\);", base, re.S).group()
    top = once(top, original, """assign ram_write[g] = load || store;
        assign ram_addr[g] = load ? address : addr;
        assign ram_din[g] = load ? loaded_word : {2{store_value}};
        assign ram_mask[g] = {{16{load || store_high}}, {16{load || !store_high}}};
        assign word = ram_dout[g];""")
    body = (src / "lane_group.sv").read_text()
    if name != V1:
        body += "\n" + (src / "reaction.sv").read_text()
    macro = (ROOT / "chip/rtl/macro.sv").read_text()
    return ("`ifndef SIM\n/* verilator lint_off UNDRIVEN */\n/* verilator lint_off UNUSEDSIGNAL */\n"
            + macro + "/* verilator lint_on UNUSEDSIGNAL */\n/* verilator lint_on UNDRIVEN */\n`endif\n"
            + body + "\n" + top + "\n`default_nettype wire\n")


def bundle(dest, name, groups):
    """Create a complete, offline source package for an unmodified TT harden."""
    design = fixed_rtl(name, groups)
    config = json.loads((RECIPE / "src/config.json").read_text())
    instances = config["MACROS"][CELL]["instances"]
    for i in range(groups, 3):
        del instances[f"sram{i}"]
    config["PDN_MACRO_CONNECTIONS"] = [
        item for item in config["PDN_MACRO_CONNECTIONS"] if item.split()[0] in instances]
    plugin = once((RECIPE / "odb_stripes.py").read_text(),
                  'demand(len(cuts) == 45, "expected 3 SRAMs")',
                  f'demand(len(cuts) == {15 * groups}, "expected {groups} SRAMs")')
    dest.mkdir(parents=True, exist_ok=False)
    (dest / "src").mkdir()
    (dest / "docs").mkdir()
    for item in ("src/pdn_cfg.tcl", "src/signoff.sdc", "librelane_plugin_sram_pdn.py",
                 "info.yaml", "docs/info.md", "LICENSE", "harden.sh", "verify_route.py"):
        shutil.copyfile(RECIPE / item, dest / item)
    (dest / "odb_stripes.py").write_text(plugin)
    (dest / "src/project.sv").write_text(design)
    (dest / "src/config.json").write_text(json.dumps(config, indent=2) + "\n")
    (dest / "variant.json").write_text(json.dumps(dict(name=name, groups=groups,
        rtl_sha256=digest(dest / "src/project.sv")), indent=2) + "\n")
    files = sorted(p for p in dest.rglob("*") if p.is_file())
    (dest / "source.sha256").write_text("".join(
        f"{digest(p)}  {p.relative_to(dest)}\n" for p in files))


SCRIPT = f"""read_verilog -sv project.sv
synth -top {TOP} -flatten -noabc
check -assert
dfflibmap -liberty cells.lib
abc -liberty cells.lib -constr abc.constr -D 6000
clean
delete t:$scopeinfo
tee -q -o stats.json stat -liberty cells.lib -json
write_verilog -noattr -noexpr mapped.v
"""


def area(stats, groups):
    cells = stats["num_cells_by_type"]
    if cells.get(CELL) != groups or any(
            k != CELL and (not k.startswith("sg13cmos5l_") or "latch" in k) for k in cells):
        raise ValueError(f"unmapped logic, latch or wrong SRAM count: {cells}")
    return dict(logic_um2=round(stats["area"], 3), macros=cells[CELL],
                estimated_total_um2=round(stats["area"] + groups * FOOTPRINT, 3),
                flops=sum(n for k, n in cells.items() if k.startswith("sg13cmos5l_df")),
                standard_cells=sum(cells.values()) - groups)


def measure(pair):
    name, groups = pair
    folder = WORK / f"{name}-g{groups}"
    folder.mkdir(exist_ok=True, parents=True)
    (folder / "project.sv").write_text(fixed_rtl(name, groups))
    shutil.copyfile(LIB, folder / "cells.lib")
    (folder / "abc.constr").write_text("set_driving_cell sg13cmos5l_buf_1\nset_load 10\n")
    (folder / "map.ys").write_text(SCRIPT)
    with (folder / "map.log").open("w") as log:
        run = subprocess.run(["yosys", "-s", "map.ys"], cwd=folder, stdout=log,
                             stderr=subprocess.STDOUT, timeout=600)
    output = (folder / "map.log").read_text()
    if run.returncode:
        raise ValueError(f"{folder}/map.log\n{output[-1500:]}")
    row = area(json.loads((folder / "stats.json").read_text())["design"], groups)
    # ABC's network timing omits the SRAM, clock tree and external timing.
    # It is only a relative combinational delay proxy for the logic mapper.
    delay = re.findall(r"\bDelay\s*=\s*([0-9.]+)\s*ps", output)
    row.update(architecture=name, groups=groups, rtl_sha256=digest(folder / "project.sv"),
               netlist_sha256=digest(folder / "mapped.v"),
               abc_logic_delay_ps=float(delay[-1]) if delay else None)
    print(name, groups, row["standard_cells"], row["logic_um2"], row["abc_logic_delay_ps"], flush=True)
    return row


def sweep(groups, names, jobs, destination):
    pairs = [(v, g) for g in groups for v in names]
    if len(set(pairs)) != len(pairs):
        raise ValueError("duplicate variants")
    with ThreadPoolExecutor(jobs) as pool:
        rows = list(pool.map(measure, pairs))
    for row in rows:
        actual = fixed_rtl(row["architecture"], row["groups"])
        if row["rtl_sha256"] != sha256(actual.encode()).hexdigest():
            raise ValueError("RTL changed during sweep, rerun before publishing")
    result = dict(level="mapped gates, pre-layout", library_sha256=digest(LIB),
                  yosys=subprocess.check_output(["yosys", "-V"], text=True).strip(),
                  memory_area_um2=round(FOOTPRINT, 4), clock_target_hz=48000000,
                  limitations="No routing or timing signoff. ABC delay excludes SRAM and I/O. "
                              "Area excludes clock tree, PDN, routing and physical repairs.",
                  rows=rows)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2) + "\n")


def timing_package(dest, report):
    """Copy fresh, hash-matched mapped netlists to a standalone OpenSTA job."""
    data = json.loads(report.read_text())
    files = {}
    for row in data["rows"]:
        name, groups = row["architecture"], row["groups"]
        design = fixed_rtl(name, groups)
        tag = f"{name}-g{groups}"
        path = WORK / tag / "mapped.v"
        if (sha256(design.encode()).hexdigest() != row["rtl_sha256"]
                or digest(path) != row["netlist_sha256"] or tag in files):
            raise ValueError(f"stale or duplicate mapping for {tag}")
        files[tag] = row["netlist_sha256"]
    if not files:
        raise ValueError("no maps")
    dest.mkdir(parents=True, exist_ok=False)
    for tag in files:
        (dest / tag).mkdir()
        shutil.copyfile(WORK / tag / "mapped.v", dest / tag / "mapped.v")
    for script in ("mapped.tcl", "timing.py", "sta.sh", "pin_windows.py"):
        shutil.copyfile(RECIPE / script, dest / script)
    (dest / "maps.json").write_text(json.dumps(files, indent=2) + "\n")


def audit(report, timing, windows=None):
    """Reject stale or incomplete archives even when synthesis tools are absent."""
    data = json.loads(report.read_text())
    sta = json.loads(timing.read_text())
    expected = {f"{name}-g{g}" for name in (V1, *NAMES) for g in (1, 2, 3)}
    if (set(sta["rows"]) != expected or len(data["rows"]) != len(expected)
            or sta["constraints_sha256"] != digest(RECIPE / "mapped.tcl")):
        raise ValueError("incomplete results or mismatched constraints")
    corners = {"slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m40C"}
    for row in data["rows"]:
        name, g = row["architecture"], row["groups"]
        key = f"{name}-g{g}"
        if key not in expected:
            raise ValueError("unexpected or duplicate map " + key)
        expected.remove(key)
        result = sta["rows"][key]
        if (sha256(fixed_rtl(name, g).encode()).hexdigest() != row["rtl_sha256"]
                or result["netlist_sha256"] != row["netlist_sha256"]
                or row["macros"] != g or not 0 < row["flops"] < row["standard_cells"]
                or abs(row["logic_um2"] + g * FOOTPRINT - row["estimated_total_um2"]) > 0.002
                or set(result["corners"]) != corners):
            raise ValueError("stale evidence or missing resource for " + key)
        for corner, values in result["corners"].items():
            if (not all(math.isfinite(values[x]) for x in ("setup_ns", "hold_ns",
                    "setup_tns_ns", "hold_tns_ns")) or values["electrical_violations"] < 0
                    or (corner.startswith("typ") and values["cells_sha256"] != data["library_sha256"])):
                raise ValueError("timing metrics or cell library mismatch for " + key)
    if windows:
        from physical.pin_windows import margins
        pins = json.loads(windows.read_text())
        pair = sta["rows"]["extended-g3"]
        if (pins["variant"] != "extended-g3" or pins["netlist_sha256"] != pair["netlist_sha256"]
                or pins["constraints_sha256"] != sta["constraints_sha256"]
                or pins["checker_sha256"] != digest(RECIPE / "pin_windows.py")
                or set(pins["corners"]) != corners):
            raise ValueError("stale pin timing evidence")
        for key, corner in pins["corners"].items():
            for field in ("cells_sha256", "sram_sha256"):
                if corner[field] != pair["corners"][key][field]:
                    raise ValueError("pin timing libraries differ")
            if set(corner["by_launch"]) != {"firmware", "fast_msb", "fast_lsb"}:
                raise ValueError("missing launch domains")
            for group in (corner["pins"], *corner["by_launch"].values()):
                if [r["pin"] for r in group] != list(range(7)):
                    raise ValueError("incomplete output coverage")
                for pin in group:
                    if any(pin[k] != v for k, v in margins(pin["arrivals_ns"]).items()):
                        raise ValueError("inconsistent output window")
    return len(data["rows"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    stage = commands.add_parser("bundle")
    stage.add_argument("dest", type=Path)
    stage.add_argument("--name", choices=NAMES, default="extended")
    stage.add_argument("--groups", type=int, choices=(1, 2, 3), default=3)
    timing = commands.add_parser("timing")
    timing.add_argument("dest", type=Path)
    timing.add_argument("--report", type=Path, default=WORK / "results.json")
    archived = commands.add_parser("audit")
    archived.add_argument("--report", type=Path, default=ROOT / "evidence/physical.json")
    archived.add_argument("--timing", type=Path, default=ROOT / "evidence/physical-timing.json")
    archived.add_argument("--windows", type=Path, default=ROOT / "evidence/physical-windows.json")
    run = commands.add_parser("sweep")
    run.add_argument("--groups", nargs="+", type=int, choices=(1, 2, 3), default=(1, 2, 3))
    run.add_argument("--names", nargs="+", choices=(V1, *NAMES), default=(V1, *NAMES))
    run.add_argument("--jobs", type=int, default=3)
    run.add_argument("--output", type=Path, default=WORK / "results.json")
    args = parser.parse_args()
    if args.command == "bundle":
        bundle(args.dest, args.name, args.groups)
    elif args.command == "audit":
        print(audit(args.report, args.timing, args.windows), "source-matched maps with three corners each")
    elif args.command == "timing":
        timing_package(args.dest, args.report)
    else:
        sweep(args.groups, args.names, args.jobs, args.output)


if __name__ == "__main__":
    main()
