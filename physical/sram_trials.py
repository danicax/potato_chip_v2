"""Screen placement-only edits of the shared SRAM path before filling the die."""
from argparse import ArgumentParser
from pathlib import Path
import re

from experiments import registered_oe as oe
from physical import (hold_compare, joint_final, joint_review, margins, oe_chain,
                      oe_review as review, pin_windows as pw)
from physical.loads import require
from physical.oe_margin import shorten
from v2.physical import ROOT, digest

BASE = ROOT/"evidence/joint-final.json"
BANKS = {"down": shorten.DOWN, "up": shorten.UP}
NETS = {k: [wire, *(f"net{i}" for i in cells)] for (k, cells), wire in
        zip(BANKS.items(), ("_06060_", "_06061_"))}


def sources():
    paths = (Path(__file__), Path(shorten.__file__), shorten.SOURCE/"finish_joint.sh",
             shorten.SOURCE/"hold.sh", shorten.SOURCE/"hold.tcl", ROOT/"physical/oe_eco/assess.sh",
             ROOT/"physical/oe_eco/finish.sh", ROOT/"physical/oe_eco/measure.sh")
    return {str(p.resolve().relative_to(ROOT)): digest(p) for p in paths}


def common_paths(report, base):
    """Count actual paths sharing both chains in the 1,000-path parent report."""
    ref = base["path_reports"]["nom_slow_1p08V_125C"]["setup"]
    require(digest(report) == ref["report_sha256"], "unrelated SRAM path report")
    paths = report.read_text().split("\nStartpoint: ")[1:]
    require(len(paths) == ref["paths"], "missing timing paths")
    shared = []
    for path in paths:
        slack, = re.findall(r"^\s*(-?\d+\.\d+)\s+slack \(MET\)$", path, re.M)
        if float(slack) >= 1:
            continue
        data = path.split("data arrival time")[0]
        chain = re.findall(r" ([^ /]+)/X \(sg13cmos5l_buf_1\)", data)
        targets = [f"wire{k}" for k in shorten.TRIALS["both"]]
        bit, = re.findall(r"sram1/A_DOUT\[(\d+)\] ", data)
        require([n for n in chain if n in targets] == targets, "different shared critical path")
        endpoint, = re.findall(r"^Endpoint: (\S+)", path, re.M)
        shared.append(dict(bit=int(bit), end=endpoint, slack_ns=float(slack)))
    return shared


def capacitance(spef):
    """Sum the reported D_NET totals, without treating them as chip power."""
    text = spef.read_text()
    header, body = text.split("\n*D_NET ", 1)
    require(header.count("*C_UNIT 1 PF\n") == 1, "expected SPEF capacitance in pF")
    names = {v: k for k, v in re.findall(r"^(\*\d+) (\S+)$", header, re.M)}
    totals = dict(re.findall(r"^\*D_NET (\*\d+) (\S+)$", "*D_NET "+body, re.M))
    return {group: {n: round(1000*float(totals[names[n]]), 7) for n in nets}
            for group, nets in NETS.items()}


def placements(before, after, name):
    def components(path):
        section = path.read_text().split("\nCOMPONENTS ")[1].split("END COMPONENTS")[0]
        first, *cells = section.splitlines()
        require(first == "39715 ;" and len(cells) == 39715, "wrong component count")
        return cells
    def cell(line):
        m = re.fullmatch(r"    - wire(\d+) sg13cmos5l_buf_1 \+ SOURCE TIMING \+ PLACED "
                         r"\( (\d+) (\d+) \) (\w+) ;", line)
        require(m, "unexpected change to component type")
        return m[1], [int(m[2]), int(m[3]), m[4]]
    moves = {}
    for old, new in zip(components(before), components(after)):
        if old == new:
            continue
        left, a = cell(old)
        right, b = cell(new)
        require(left == right and left not in moves, "changed component identity")
        moves[left] = [a, b]
    require(set(moves) == set(map(str, shorten.TRIALS[name])), "unexpected set of moved repeaters")
    return moves


def verify_edit(parent, folder, name):
    ref = oe.read(joint_final.COMPARISON)
    winner, = [t for t in ref["trials"] if t["name"] == ref["selected"]]
    require(digest(parent/"rerouted.odb") == shorten.PARENT and
            digest(parent/"rerouted.def") == ref["placement"]["layouts"][-1], "wrong placement")
    require(digest(folder/review.NET) == digest(parent/review.NET) == winner["windows"]["netlist_sha256"]
            and digest(folder/oe_chain.PNL) == digest(parent/oe_chain.PNL) == ref["placement"]["powered_netlist"],
            "gate or supply netlist changed")
    shell, tcl = shorten.recipe(name)
    require((folder/"hold.tcl").read_text() == tcl and (folder/"hold.sh").read_text() == shell
            and (folder/"threshold-ps").read_text() == name+"\n", "different placement recipe")
    oe_chain.final_count(folder)
    log = (folder/"edit.log").read_text()
    touched, = re.findall(r"^Affected nets (.+)$", log, re.M)
    require(touched.split() == [n for k in BANKS if k == name or name == "both" for n in NETS[k]]
            and (folder/"rerouted.drc").stat().st_size == 0
            and all(f"Found 0 {k} violations." in log for k in ("net", "pin"))
            and all(f"All shapes on net {rail} are connected." in log for rail in oe_chain.SUPPLIES.values()),
            "routing, antenna or power failure")
    return placements(parent/"rerouted.def", folder/"rerouted.def", name)


def timing(folder, w):
    result = {}
    for corner, pins in w["corners"].items():
        log = folder/"windows"/(corner+".log")
        require(digest(log) == pins["log_sha256"] and pw.parse(log.read_text()) == pins["pins"],
                "wrong pin log")
        sta = folder/(corner+".log")
        text = sta.read_text()
        require(not re.search(r"^(Warning|Error):", text, re.M) and "Startpoint:" in text, "STA failure")
        setup, = re.findall(r"^worst slack max\s+(-?[\d.]+)$", text, re.M)
        hold, = re.findall(r"^worst slack min\s+(-?[\d.]+)$", text, re.M)
        result[corner] = dict(setup_ns=float(setup), hold_ns=float(hold), log=digest(sta),
                              violations=text.split("Startpoint:", 1)[0].count("(VIOLATED)"))
    return result


def affected(stress, monitored):
    """Read a maximum delay for each of the original destinations, even if
    the longest path to a destination changes its starting register.
    """
    path = stress/"slow_1p08V_125C_500.log"
    body = path.read_text().split("@@POINT 0 500 250\n")[1].split("@@POINT ")[0]
    endpoints, _ = margins.endpoints(body.split("@@EDGE setup\n")[1], "max")
    return [dict(end=p["end"], slack_ns=endpoints[p["end"]+"/D"][0],
                 start=endpoints[p["end"]+"/D"][1]) for p in monitored]


def preserves_timing(stress, base):
    low = joint_review.minimum
    return (low(stress, 250, 500, "setup") > low(base, 250, 500, "setup")
            and low(stress, 250, 500, "hold") >= low(base, 250, 500, "hold")
            and all(low(stress, ps, bp, edge) > 0 for edge in ("setup", "hold")
                    for ps, bp in ((310, 500), (300, 600)))
            and low(stress, 300, 750, "setup") > 0)


def eligible(stress, base):
    low = joint_review.minimum
    return (preserves_timing(stress, base)
            and low(stress, 300, 750, "hold") >= low(base, 300, 750, "hold"))


def repairable(stress, base):
    """Only for a follow-up delay experiment. The final must pass both edges."""
    low = joint_review.minimum
    return (preserves_timing(stress, base)
            and low(stress, 300, 750, "hold") >= low(base, 300, 750, "hold") - .001
            and all(margins.point(stress, c, 300, 750)["hold"]["violations"]
                    <= margins.point(base, c, 300, 750)["hold"]["violations"] for c in pw.CORNERS))


def choose(trials, base, screen=eligible):
    good = [t for t in trials if screen(t["stress"], base)
            and not any(row["violations"] for row in t["timing"].values())]
    if not good:
        return None
    return max(good, key=lambda r: (joint_review.minimum(r["stress"], 250, 500, "setup"),
                                    -len(r["moves"])))["name"]


def selection(trials, base):
    selected = choose(trials, base)
    return dict(selected=selected, repair_seed=selected or choose(trials, base, repairable))


def validate_paths(paths, monitored, stress):
    import math
    require([r["end"] for r in paths] == [p["end"] for p in monitored], "different recipients")
    worst = margins.point(stress, "slow", 250)["setup"]
    for item in paths:
        require(item["start"] and math.isfinite(item["slack_ns"]) and
                worst["worst_ns"] <= item["slack_ns"] < pw.PERIOD, "implausible SRAM path")
        if worst["end"] == item["end"]+"/D":
            require((item["slack_ns"], item["start"]) == (worst["worst_ns"], worst["start"]),
                    "wrong limiting recipient")


def validate(data):
    from physical.oe_rebuild import fingerprint
    base = oe.read(BASE)
    joint_final.validate(base)
    parent = oe.read(joint_final.COMPARISON)
    winner, = [t for t in parent["trials"] if t["name"] == parent["selected"]]
    require(data["base"] == digest(BASE) and data["database"] == shorten.PARENT == base["database"]
            and data["sources"] == sources() and data["level"] == "pre-fill placement only"
            and data["powered"] == parent["placement"]["powered_netlist"]
            and data["netlist"] == winner["windows"]["netlist_sha256"]
            and data["parent_spef"] == winner["windows"]["spef_sha256"]
            and fingerprint(data["monitored"]) ==
            "9aee88d0efd584ed6445a6dfcba18d03865b6c0efde4d8bac2b63d1ccb8cc16d",
            "unrelated parent or coverage")
    trials = data["trials"]
    require([t["name"] for t in trials] == list(shorten.TRIALS)
            and len({base["database"], *(r["database"] for r in trials)}) == 1+len(trials)
            and len({r["windows"]["spef_sha256"] for r in [winner, *trials]}) == 1+len(trials),
            "missing or repeated placement trial")
    for obj in [data, *trials]:
        cap = obj["cap_ff"]
        require(set(cap) == set(NETS) and all(set(cap[k]) == set(v) and
                all(0 < cap[k][n] < 500 for n in v) for k, v in NETS.items()), "wrong parasitic coverage")
    for row in trials:
        name, w = row["name"], row["windows"]
        require(set(row["moves"]) == set(map(str, shorten.TRIALS[name]))
                and all(before != after and all(x % 480 == y % 3780 == 0 and face in ("N", "S", "FN", "FS")
                        for x, y, face in (before, after)) for before, after in row["moves"].values())
                and review.hashes([row["database"], row["route_log"], row["def"], w["spef_sha256"]])
                and row["powered"] == data["powered"] and w["netlist_sha256"] == data["netlist"]
                and w["variant"] == base["windows"]["variant"]
                and w["constraints_sha256"] == base["windows"]["constraints_sha256"],
                "incorrect placement or netlist")
        require(all(sum(row["cap_ff"][k].values()) < sum(data["cap_ff"][k].values())
                    for k in BANKS if k == name or name == "both"), "moved chain did not shorten")
        review.pins(w, base["waveforms"]["launch"])
        require(set(row["timing"]) == set(pw.CORNERS) and all(
                type(t["violations"]) is int and t["violations"] >= 0 and review.hashes([t["log"]])
                and all(w["corners"][c][k] == base["windows"]["corners"][c][k]
                        for k in ("sram_sha256", "cells_sha256")) for c, t in row["timing"].items()),
                "invalid electrical checks")
        margins.validate(row["stress"], hold_compare.prefill_ref(row, base))
        validate_paths(row["paths"], data["monitored"], row["stress"])
    require(all(data[k] == v for k, v in selection(trials, base["stress"]).items()), "incorrect selection")


def compare(parent, root):
    base = oe.read(BASE)
    report, = parent.glob("finish/runs/wokwi/*-openroad-stapostpnr/nom_slow_1p08V_125C/max.rpt")
    parent_spef = digest(parent/"tt_um_lanes.nom.spef")
    monitored = common_paths(report, base)
    trials = []
    for name in shorten.TRIALS:
        folder = root/name
        moves = verify_edit(parent, folder, name)
        windows = oe.read(folder/"trial/windows/windows.json")
        spef = folder/"tt_um_lanes.nom.spef"
        require(windows["netlist_sha256"] == digest(folder/review.NET)
                and windows["spef_sha256"] == digest(spef), "wrong extraction")
        row = dict(name=name, database=digest(folder/"rerouted.odb"), windows=windows, moves=moves,
                   cap_ff=capacitance(spef), route_log=digest(folder/"edit.log"), powered=digest(folder/oe_chain.PNL),
                   timing=timing(folder/"trial", windows), paths=affected(folder/"stress", monitored))
        row["def"] = digest(folder/"rerouted.def")
        row["stress"] = margins.collect(folder/"stress", hold_compare.prefill_ref(row, base))
        trials.append(row)
    data = dict(base=digest(BASE), sources=sources(), database=shorten.PARENT, parent_spef=parent_spef,
                level="pre-fill placement only", monitored=monitored, trials=trials,
                cap_ff=capacitance(parent/"tt_um_lanes.nom.spef"), netlist=digest(parent/review.NET),
                powered=digest(parent/oe_chain.PNL), **selection(trials, base["stress"]))
    validate(data)
    return data


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("parent", "root", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    result = compare(args.parent.resolve(), args.root.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    oe.save(args.output, result)
    print("Placement alone", result["selected"], "delay trial seed", result["repair_seed"])
