"""Compare isolated minimum-delay experiments to the registered layout.

Pre-fill trials must qualify on their own extracted wiring. They never borrow
a checker result or a delay file from the completed layout.
"""
from argparse import ArgumentParser
from pathlib import Path
import re

from experiments import io_sweep, registered_oe as oe
from physical import margins, oe_chain, oe_reset, oe_review, oe_waveforms, pin_windows as pw
from physical.loads import require
from physical.oe_margin import balanced
from v2.physical import ROOT, digest

DELAY = "sg13cmos5l_dlygate4sd3_1"
TARGETS = (64571, 64529, 64638, 65227, 65076, 65075, 64560, 64559, 65074, 65088, 65089,
           63729, 64791, 65260, 64063, 64014, 64628, 63999, 64053, 65062, 64785, 64030)
LIMITS = {50: 4, 60: 22}
TRIALS = {"hold50": 50, "hold60": 60, "balanced": 60}
NET = oe_chain.NETLIST
SCRIPTS = ROOT/"physical/oe_margin"


def sources():
    return {str(p.relative_to(ROOT)): digest(p) for p in (
        Path(__file__).resolve(), SCRIPTS/"hold.tcl", SCRIPTS/"hold.sh", SCRIPTS/"balanced.py",
        ROOT/"physical/oe_eco/assess.sh")}


def targets(finish, threshold):
    report, = (finish/"runs/wokwi").glob("*-openroad-stapostpnr/nom_fast_1p32V_m40C/min.rpt")
    parts = report.read_text().split("\nStartpoint: ")[1:]
    require(len(parts) == 1000, "wrong reference hold report")
    found = []
    for part in parts:
        slack, = re.findall(r"^\s*(-?\d+\.\d+) +slack \(MET\)$", part, re.M)
        if float(slack)*1000 < threshold:
            dest, = re.findall(r"^Endpoint: _(\d+)_ ", part, re.M)
            found.append(int(dest))
    require(found == list(TARGETS[:LIMITS[threshold]]), "review changed target list")
    return found


def verify_insertion(old, new, expected, mixed=False, powered=False):
    """Check that the delay really sits between the old D net and just this D pin."""
    def ports(text, name):
        body, = re.findall(r"\s"+name+r"\s*\(([^;]+)\);", text)
        pairs = re.findall(r"\.(\w+)\(([^)]+)\)", body)
        require(len(pairs) == len(set(p for p, _ in pairs)) == len(body.split(",")), "duplicate or malformed port")
        return {p: n.strip() for p, n in pairs}
    inserted = re.findall(r"(sg13cmos5l_\w+)\s+eco_margin(\d+)\s*\(", new)
    wanted = {n: io_sweep.BUFFER if mixed and n == 64560 else DELAY for n in expected}
    require(len(inserted) == len(wanted) and {int(i): t for t, i in inserted} == wanted, "wrong extra delays")
    for n in expected:
        wire = f"eco_margin{n}_net"
        cell = ports(new, f"eco_margin{n}")
        supplies = oe_chain.SUPPLIES if powered else {}
        require(cell == {"A": ports(old, f"_{n}_")["D"], "X": wire, **supplies}
                and ports(new, f"_{n}_")["D"] == wire
                and new.count("("+wire+")") == 2, "bypassed or misplaced delay")


def measure(trial, original, antenna, work, name=None):
    cutoff = int((trial/"threshold-ps").read_text())
    require(digest(original/"rerouted.odb") == oe.read(ROOT/"evidence/oe-route.json")["chain"]["databases"]["powered"],
            "wrong comparison layout")
    selected = targets(original/"finish", cutoff)
    name = name or f"hold{cutoff}"
    require(TRIALS[name] == cutoff, "wrong threshold")
    mixed = name == "balanced"
    tcl = balanced.recipe() if mixed else (SCRIPTS/"hold.tcl").read_text()
    require((trial/"hold.tcl").read_text() == tcl and digest(trial/"hold.sh") == digest(SCRIPTS/"hold.sh"),
            "different hold recipe")
    log = (trial/"edit.log").read_text()
    oe_chain.final_count(trial)
    require((trial/"rerouted.drc").stat().st_size == 0 and
            all(f"Found 0 {what} violations." in log for what in ("net", "pin"))
            and all(f"All shapes on net {rail} are connected." in log for rail in ("VGND", "VPWR")),
            "failed routing, antenna or power check")
    require(oe_chain.diode_ports((original/oe_chain.PNL).read_text()) ==
            oe_chain.diode_ports((trial/oe_chain.PNL).read_text()), "diode wiring changed")
    net = trial/NET
    verify_insertion((original/NET).read_text(), net.read_text(), selected, mixed)
    verify_insertion((original/oe_chain.PNL).read_text(), (trial/oe_chain.PNL).read_text(),
                     selected, mixed, powered=True)
    windows = oe.read(trial/"trial/windows/windows.json")
    require(windows["netlist_sha256"] == digest(net) and
            windows["spef_sha256"] == digest(trial/"tt_um_lanes.nom.spef"), "stale pre-fill inputs")
    proof = oe_reset.prove(net, work)
    cold = oe_reset.cold(net, work)
    conn = oe_reset.compare(antenna/NET, net, proof)
    launch = oe_waveforms.structure(net)[2]["launch"]
    timing = {}
    for corner in pw.CORNERS:
        path = trial/("trial/"+corner+".log")
        timer = path.read_text()
        require(not re.search(r"^(Warning|Error):", timer, re.M), "STA diagnostic")
        pin_log = trial/("trial/windows/"+corner+".log")
        pins = windows["corners"][corner]
        require(digest(pin_log) == pins["log_sha256"] and pw.parse(pin_log.read_text()) == pins["pins"],
                "window report mismatch")
        setup, = re.findall(r"^worst slack max\s+(-?[\d.]+)$", timer, re.M)
        hold, = re.findall(r"^worst slack min\s+(-?[\d.]+)$", timer, re.M)
        timing[corner] = dict(setup_ns=float(setup), hold_ns=float(hold), log=digest(path),
                              violations=timer.split("Startpoint:", 1)[0].count("(VIOLATED)"))
    costs = io_sweep.area_costs()
    area = (len(selected)-int(mixed))*costs[DELAY] + int(mixed)*costs[io_sweep.BUFFER]
    return dict(name=name, threshold_ps=cutoff, targets=selected, timing=timing, launch=launch, windows=windows,
                database=digest(trial/"rerouted.odb"), route_log=digest(trial/"edit.log"), connectivity=conn,
                cold=cold, proof=proof, extra_area_um2=round(area, 4))


def worst(trial, name):
    return min(r[name] for r in trial["timing"].values())


def select(trials, reference):
    # Require 50 ps of additional uncertainty and preserve the reference
    # setup slack to within 1 ps. Prefer the largest surviving hold margin.
    setup = min(r["setup_ns"] for r in reference["route"]["corners"].values())
    eligible = [row for row in trials if worst(row, "hold_ns") > 0.050
                and worst(row, "setup_ns") >= setup-0.001
                and not any(t["violations"] for t in row["timing"].values())]
    best = max(eligible, key=lambda r: (worst(r, "hold_ns"), -r["extra_area_um2"]), default=None)
    return best["name"] if best else None


def prefill_ref(t, ref):
    return dict(route=dict(hashes={"nl": t["windows"]["netlist_sha256"]},
                          corners={"nom_"+key: {name: row[name] for name in ("setup_ns", "hold_ns")}
                                   for key, row in t["timing"].items()}),
                windows=t["windows"], loads=dict(libraries=ref["loads"]["libraries"]))


def validate(data, ref):
    trials = data["trials"]
    require(data["sources"] == sources() and data["reference"] == ref["chain"]["databases"]["powered"]
            and data["level"] == "pre-fill incremental routing" and data["release"] is False
            and [(r["name"], r["threshold_ps"]) for r in trials] == list(TRIALS.items()), "incomplete experiment")
    require(len({r["database"] for r in trials} | {data["reference"]}) == 4 and
            len({r["windows"]["netlist_sha256"] for r in trials} | {ref["route"]["hashes"]["nl"]}) == 4,
            "reused placement or netlist")
    for t in trials:
        count = LIMITS[t["threshold_ps"]]
        mixed = int(t["name"] == "balanced")
        require(t["targets"] == list(TARGETS[:count]) and t["extra_area_um2"] == round((count-mixed)*16.3296 + mixed*14.5152, 4)
                and set(t["timing"]) == set(pw.CORNERS), "trial scope")
        p, c, conn, w = t["proof"], t["cold"], t["connectivity"], t["windows"]
        require(w["variant"] == ref["windows"]["variant"] and
                p["netlist_sha256"] == c["netlist_sha256"] == w["netlist_sha256"] == conn["repaired_sha256"]
                and oe_review.hashes([t["database"], t["route_log"], w["spef_sha256"], w["netlist_sha256"]]),
                "inconsistent timing or logic inputs")
        oe_review.pins(w, t["launch"])
        margins.validate(t["stress"], prefill_ref(t, ref))
        for corner, results in t["timing"].items():
            require(oe_review.hashes([results["log"]]) and type(results["violations"]) is int
                    and results["violations"] >= 0 and
                    all(-pw.PERIOD < results[e] < pw.PERIOD for e in ("setup_ns", "hold_ns"))
                    and all(w["corners"][corner][k] == ref["windows"]["corners"][corner][k]
                            for k in ("cells_sha256", "sram_sha256")), "invalid STA results")
        require(all(p[k] == ref["proof"][k] for k in ("reset_and_disable", "guard_equivalence", "guards",
                    "stuck_enable_rejected", "library_sha256", "cuts", "free_inputs"))
                and c["rows"] == ref["cold"]["rows"] and c["unknown_first"] == 0, "unsafe reset")
        extra = ref["connectivity"]["added"].copy()
        extra[DELAY] += count-mixed
        extra[io_sweep.BUFFER] += mixed
        require(conn == dict(ref["connectivity"], added=extra, repaired_sha256=w["netlist_sha256"]),
                "unexpected wiring change")
    require(data["selected"] == select(trials, ref), "stale comparison")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("powered", "antenna", "trial50", "trial60", "balanced",
                 "margin50", "margin60", "margin_balanced", "work"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    ref = oe.read(ROOT/"evidence/oe-route.json")
    args.work.mkdir(parents=True, exist_ok=True)
    trials = [measure(folder, args.powered, args.antenna, args.work/name, name)
              for name, folder in zip(TRIALS, (args.trial50, args.trial60, args.balanced))]
    for t, raw in zip(trials, (args.margin50, args.margin60, args.margin_balanced)):
        t["stress"] = margins.collect(raw, prefill_ref(t, ref))
    data = dict(sources=sources(), reference=ref["chain"]["databases"]["powered"],
                level="pre-fill incremental routing", release=False, trials=trials,
                selected=select(trials, ref))
    validate(data, ref)
    oe.save(args.work/"hold-comparison.json", data)
    print("Selected trial", data["selected"])
