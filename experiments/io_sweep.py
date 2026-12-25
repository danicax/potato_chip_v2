"""Mapped electrical trials. This does not alter the physical checkpoint."""
from argparse import ArgumentParser
import json
from pathlib import Path
import re
import shutil
import subprocess

from experiments.registered_oe import WORK, NAME, require, read, save
from physical import pin_windows as pw
from physical.eco import connectivity
from v2.physical import ROOT, digest, LIB, once

DEST = WORK / "sweep"
TARGET_PS = 350
TRIALS = {f"oe-{d}": d for d in range(4)}
BUFFER, DELAY = "sg13cmos5l_buf_4", "sg13cmos5l_dlygate4sd3_1"


def candidate(net, depth):
    """Split all six 16-way write masks into four balanced groups each."""
    require(depth in TRIALS.values(), "invalid delay depth")
    added = []
    for group in range(3):
        old, new = [], []
        for bit in (16, 0):
            driver = f"\\ram_mask[{group}] [{bit}]"
            old.extend([driver] * 16)
            for branch in range(4):
                tag = f"eco_mask_{group}_{bit}_{branch}"
                added += [f"  wire {tag}_q;", f"  {BUFFER} {tag} (.A({driver}), .X({tag}_q));"]
                new.extend([tag + "_q"] * 4)
        def vector(names):
            return ".A_BM({ " + ", ".join(names) + " })"
        net = once(net, vector(old), vector(new))
    if depth:
        for pin in range(7):
            driver = f"\\bank.drive [{pin}]"
            for stage in range(depth):
                tag = f"eco_oe_{pin}_{stage}"
                out = f"{tag}_q" if stage + 1 < depth else f"uio_oe[{pin}]"
                if stage + 1 < depth:
                    added.append(f"  wire {out};")
                added.append(f"  {DELAY} {tag} (.A({driver}), .X({out}));")
                driver = out
        net = once(net, "assign uio_oe = { 1'h0, \\bank.drive  };", "assign uio_oe[7] = 1'b0;")
    wires = "\n".join(x for x in added if x.startswith("  wire "))
    cells = "\n".join(x for x in added if not x.startswith("  wire "))
    anchor = "  input [7:0] ui_in;"
    net = once(net, anchor, wires + "\n" + anchor)
    return once(net, "endmodule", cells + "\nendmodule")


def prepare():
    DEST.mkdir(exist_ok=True, parents=True)
    for f in ("sta.sh", "timing.py", "mapped.tcl", "pin_windows.py"):
        shutil.copyfile(ROOT / "physical" / f, DEST / f)
    base = WORK / "mapped.v"
    maps, comparisons = {}, {}
    for name, depth in TRIALS.items():
        folder = DEST / name
        folder.mkdir(exist_ok=True)
        net = folder / "mapped.v"
        net.write_text(candidate(base.read_text(), depth))
        comparisons[name] = connectivity.compare(base, net)
        # STA and Yosys can accept a declaration after use that Icarus cannot bind.
        subprocess.run(["iverilog", "-g2012", "-tnull", "-s", "tt_um_lanes", net,
                        ROOT / ".tools/sg13cmos5l_udp.v", ROOT / ".tools/sg13cmos5l_stdcell.v",
                        ROOT / "pulse/rtl/sram_256x32_sim.v"], check=True, timeout=120)
        maps[name] = digest(net)
        print(name, comparisons[name]["added"], flush=True)
    save(DEST / "maps.json", maps)
    save(DEST / "connectivity.json", comparisons)


def area_costs():
    text = LIB.read_text()
    return {cell: float(re.search(r"cell \(" + cell + r"\) \{\s+area : ([\d.]+);", text)[1])
            for cell in (BUFFER, DELAY)}


def score(timing, windows, cost):
    sta = timing["corners"].values()
    pins = windows["corners"].values()
    bound = min(p["turn_on_ns"] for c in pins for p in c["pins"])
    held = min(p["release_if_held_one_cycle_ns"] for c in pins for p in c["pins"])
    setup = min(r["setup_ns"] for r in sta)
    hold = min(r["hold_ns"] for r in sta)
    violations = max(r["electrical_violations"] for r in sta)
    return dict(turn_on_ns=bound, held_ns=held, setup_ns=setup, hold_ns=hold, violations=violations,
                cost_um2=round(cost, 4), eligible_for_layout=(
                    setup > 0 and violations == 0 and min(bound, held) * 1000 >= TARGET_PS))


def select(rows):
    eligible = [name for name, r in rows.items() if r["eligible_for_layout"]]
    return min(eligible, key=lambda name: rows[name]["cost_um2"], default=None)


def audit(report):
    ref = read(ROOT / "evidence/physical-timing.json")
    require(report["timing"]["constraints_sha256"] == ref["constraints_sha256"] ==
            digest(ROOT / "physical/mapped.tcl") and report["target_ps"] == TARGET_PS,
            "different mapped timing contract")
    require(set(report["timing"]["rows"]) == set(report["windows"]) ==
            set(report["scores"]) == {NAME, *TRIALS} and
            set(report["connectivity"]) == set(TRIALS), "missing electrical trial")
    require(report["timing"]["level"] == "mapped gates, ideal clock, no routing"
            and set(report["cell_um2"]) == {BUFFER, DELAY}
            and all(0 < v < 100 for v in report["cell_um2"].values()), "bad model assumptions")
    for name, timing in report["timing"]["rows"].items():
        pins = report["windows"][name]
        require(pins["netlist_sha256"] == timing["netlist_sha256"] and
                pins["variant"] == name and pins["constraints_sha256"] == ref["constraints_sha256"]
                and pins["checker_sha256"] == digest(Path(pw.__file__))
                and set(pins["corners"]) == set(timing["corners"]) == set(pw.CORNERS),
                "different pin timing input")
        for c, row in timing["corners"].items():
            w = pins["corners"][c]
            require(all(row[k] == w[k] == ref["rows"]["extended-g3"]["corners"][c][k]
                        for k in ("cells_sha256", "sram_sha256")), "wrong process library")
            require([p["pin"] for p in w["pins"]] == list(range(7)) and
                    all(all(p[k] == v for k, v in pw.margins(p["arrivals_ns"]).items()) for p in w["pins"]),
                    "bad port timing")
        added = {}
        if name in TRIALS:
            link = report["connectivity"][name]
            added = {BUFFER: 24}
            if TRIALS[name]:
                added[DELAY] = 7 * TRIALS[name]
            require(link["added"] == added and link["checker_sha256"] == digest(Path(connectivity.__file__))
                    and link["original_sha256"] == report["netlist_sha256"]
                    and link["repaired_sha256"] == timing["netlist_sha256"]
                    and (link["nets"], link["terminals"]) == (23428, 86402), "wrong buffer chain")
        else:
            require(report["netlist_sha256"] == timing["netlist_sha256"], "wrong unbuffered map")
        cost = sum(report["cell_um2"][k] * n for k, n in added.items())
        require(report["scores"][name] == score(timing, pins, cost), "inconsistent electrical trial")
    require(report["selected"] == select(report["scores"]) and report["selected"] in TRIALS
            and report["scores"][NAME]["turn_on_ns"] < 0 and report["scores"][NAME]["violations"] > 0,
            "invalid selection or missing adverse control")


def collect():
    primary = WORK / "timing"
    timing = read(DEST / "timing.json")
    base = read(primary / "timing.json")
    require(all(timing[k] == base[k] for k in ("level", "constraints_sha256", "sta")), "STA mismatch")
    timing["rows"].update(base["rows"])
    windows = {name: read(DEST / f"windows-{name}/windows.json") for name in TRIALS}
    windows[NAME] = read(primary / "windows/windows.json")
    links = read(DEST / "connectivity.json")
    costs = area_costs()
    scores = {}
    for name, row in timing["rows"].items():
        added = links[name]["added"] if name in links else {}
        scores[name] = score(row, windows[name], sum(costs[c] * n for c,n in added.items()))
    result = dict(timing=timing, windows=windows, connectivity=links, scores=scores,
                  cell_um2=costs, target_ps=TARGET_PS, netlist_sha256=digest(WORK / "mapped.v"),
                  selected=select(scores))
    print(json.dumps(scores, indent=2), result["selected"])
    audit(result)
    save(WORK / "sweep.json", result)


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("stage", choices=("prepare", "collect"))
    args = ap.parse_args()
    (prepare if args.stage == "prepare" else collect)()
