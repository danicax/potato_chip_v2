"""Compare the joint timing trials and reconnect their evidence to checkpoint 09."""
from argparse import ArgumentParser
import math
from pathlib import Path
import re

from experiments import io_sweep, registered_oe as oe
from physical import (hold_compare as hc, hold_final, margins, oe_chain, oe_rebuild,
                      oe_reset, oe_review, oe_waveforms, pin_windows as pw)
from physical.loads import require
from physical.oe_margin import joint
from v2.physical import ROOT, digest

BASE = ROOT/"evidence/hold-final.json"
RANKED = "1937212de1c1c34286e2b6e06d860b4e7f2aa1553a02239cbc8dfa4723f90376"


def sources():
    paths = (Path(__file__), Path(joint.__file__), Path(hold_final.__file__),
             ROOT/"physical/oe_margin/finish_joint.sh",
             Path(margins.__file__), ROOT/"physical/oe_eco/finish.sh", ROOT/"physical/oe_eco/measure.sh")
    return {**hc.sources(), **{str(p.resolve().relative_to(ROOT)): digest(p) for p in paths}}


def minimum(stress, ps, bp, edge):
    return min(margins.point(stress, c, ps, bp)[edge]["worst_ns"] for c in pw.CORNERS)


def qualifies(stress, baseline):
    # Preserve checkpoint 09 setup to 1 ps, never reduce its hold slack.
    limits = baseline["route"]["corners"].values()
    return (minimum(stress, 250, 500, "setup") >= min(t["setup_ns"] for t in limits)-0.001
            and minimum(stress, 250, 500, "hold") >= min(t["hold_ns"] for t in limits)
            and all(minimum(stress, ps, bp, edge) > 0 for ps, bp in ((300, 600), (310, 500))
                    for edge in ("setup", "hold")))


def select(trials, baseline):
    good = [r for r in trials if not any(t["violations"] for t in r["timing"].values())
            and qualifies(r["stress"], baseline)]
    if not good:
        return None
    def key(row):
        return (min(minimum(row["stress"], 300, 600, e) for e in ("setup", "hold")), -row["extra_area_um2"])
    return max(good, key=key)["name"]


def targeted_slacks(raw, ranking):
    """Read the actual paths, including changes of launch register after the edit."""
    result = []
    for name, edge in ((joint.FAST, "hold"), (joint.SLOW, "setup")):
        log = (raw/(name+".log")).read_text()
        block = log.split("@@POINT 1 600 300\n")[1].split("@@POINT ")[0]
        paths, _ = margins.endpoints(block.split("@@EDGE "+edge+"\n")[1].split("@@EDGE ")[0],
                                     margins.sta.EDGES[edge])
        result.append(paths)
    hold, setup = result
    return [dict(target=r["target"], hold_ns=hold[k][0], start=hold[k][1],
                 setup_ns=setup[k][0], setup_start=setup[k][1])
            for r in ranking for k in [f'_{r["target"]}_/D']]


def check_slacks(rows, ranking, stress):
    require([r["target"] for r in rows] == [r["target"] for r in ranking], "missing monitored paths")
    for edge, name in (("hold", "fast"), ("setup", "slow")):
        value = margins.point(stress, name, 300, 600)[edge]
        for r in rows:
            s = r[edge+"_ns"]
            require(math.isfinite(s) and value["worst_ns"] <= s < pw.PERIOD
                    and r["start" if edge == "hold" else "setup_start"], "bad monitored slack")
            if value["end"] == f'_{r["target"]}_/D':
                require(value["worst_ns"] == s, "monitored path differs from worst path")


def coupling(spef):
    """Audit the two new aggressors alongside the critical SRAM path in nominal SPEF."""
    text = spef.read_text()
    header = text.split("*D_NET", 1)[0]
    require(header.count("*C_UNIT 1 PF\n") == 1, "wrong parasitic units")
    names = {name: key for key, name in re.findall(r"^(\*\d+) (\S+)$", header, re.M)}
    result = {}
    for wire, n in (("net18502", 65298), ("_06061_", 64559)):
        target = f"eco_margin{n}_net"
        require(wire in names and target in names, "missing parasitic net")
        block = text.split("*D_NET "+names[wire]+" ")
        require(len(block) == 2, "missing or duplicate extracted net")
        body = block[1].split("*END", 1)[0]
        caps = body.split("*CAP\n")[1].split("*RES\n")[0]
        values = []
        for line in caps.splitlines():
            parts = line.split()
            require(len(parts) in (3, 4), "bad capacitance record")
            if len(parts) == 4 and {node.split(":")[0] for node in parts[1:3]} == {names[wire], names[target]}:
                values.append(float(parts[-1]))
        result[wire] = dict(target=n, total_ff=round(1000*float(body.split()[0]), 7),
                            coupled_ff=round(1000*math.fsum(values), 7))
    return result


MOVES = {
    "eco_margin64559": [[1218720, 79380, "N"], [1222560, 60480, "FS"]],
    "eco_margin65298": [[1191840, 71820, "N"], [1185600, 56700, "N"]],
}


def placement_control(first, second):
    """A matched pair with two changed DEF components, including orientation."""
    def components(folder):
        section = (folder/"rerouted.def").read_text().split("\nCOMPONENTS ")[1].split("END COMPONENTS")[0]
        header, *lines = section.splitlines()
        require(header == "39715 ;" and len(lines) == 39715, "missing DEF components")
        return lines
    def cell(line):
        result = re.fullmatch(r"    - (\w+) "+hc.DELAY+r" \+ PLACED \( (\d+) (\d+) \) (\w+) ;", line)
        require(result, "unexpected placement edit")
        return result[1], [int(result[2]), int(result[3]), result[4]]
    moves = {}
    for a, b in zip(components(first), components(second)):
        if a != b:
            left, old = cell(a)
            right, new = cell(b)
            require(left == right and left not in moves, "different placement identity")
            moves[left] = [old, new]
    require(moves == MOVES and all(digest(first/name) == digest(second/name)
            for name in (hc.NET, oe_chain.PNL)), "not a two-cell placement control")
    return dict(components=39715, moves=moves, powered_netlist=digest(first/oe_chain.PNL),
                layouts=[digest(f/"rerouted.def") for f in (first, second)])


def verify_edit(folder, powered, ranking, name):
    cutoff = joint.TRIALS[name]
    shell, tcl = joint.recipe(ranking, cutoff, name == "aligned")
    require((folder/"hold.tcl").read_text() == tcl and (folder/"hold.sh").read_text() == shell
            and (folder/"threshold-ps").read_text() == f"{cutoff}\n", "different edit recipe")
    log = (folder/"edit.log").read_text()
    targets = joint.targets(ranking, cutoff)
    oe_chain.final_count(folder)
    require((folder/"rerouted.drc").stat().st_size == 0
            and "Hold targets "+" ".join(map(str, targets))+"\n" in log
            and all(f"Found 0 {k} violations." in log for k in ("net", "pin"))
            and all(f"All shapes on net {r} are connected." in log for r in oe_chain.SUPPLIES.values()),
            "route, antenna or power failure")
    verify_netlists(powered, folder/hc.NET, folder/oe_chain.PNL, targets)


def verify_netlists(powered, net, pnl, targets):
    # Compare with the original powered database, counting both sets of delay edits.
    original, first = hold_final.selection()
    require(digest(powered/"rerouted.odb") == original["chain"]["databases"]["powered"], "wrong route")
    expected = first["targets"] + targets
    require(len(expected) == len(set(expected)), "repeated delay target")
    for path, power in ((net, False), (pnl, True)):
        old, new = (powered/path.name).read_text(), path.read_text()
        hc.verify_insertion(old, new, expected, mixed=True, powered=power)
        if power:
            require(oe_chain.diode_ports(old) == oe_chain.diode_ports(new), "diode load or rail changed")


def measure(folder, powered, antenna, ranking, name, work):
    cutoff = joint.TRIALS[name]
    verify_edit(folder, powered, ranking, name)
    net = folder/hc.NET
    timing = {}
    w = oe.read(folder/"trial/windows/windows.json")
    require(w["netlist_sha256"] == digest(net) and w["spef_sha256"] == digest(folder/"tt_um_lanes.nom.spef"),
            "stale pre-fill timing files")
    for c in pw.CORNERS:
        pinlog = folder/"trial/windows"/(c+".log")
        require(digest(pinlog) == w["corners"][c]["log_sha256"] and
                pw.parse(pinlog.read_text()) == w["corners"][c]["pins"], "pin log mismatch")
        path = folder/"trial"/(c+".log")
        text = path.read_text()
        require(not re.search(r"^(Warning|Error):", text, re.M), "STA diagnostic")
        setup, = re.findall(r"^worst slack max\s+(-?[\d.]+)$", text, re.M)
        hold, = re.findall(r"^worst slack min\s+(-?[\d.]+)$", text, re.M)
        timing[c] = dict(setup_ns=float(setup), hold_ns=float(hold), log=digest(path),
                         violations=text.split("Startpoint:", 1)[0].count("(VIOLATED)"))
    proof = oe_reset.prove(net, work)
    targets = joint.targets(ranking, cutoff)
    costs = io_sweep.area_costs()
    row = dict(name=name, cutoff_ps=cutoff, targets=targets, database=digest(folder/"rerouted.odb"),
               extra_area_um2=round((len(targets)-1)*costs[hc.DELAY]+costs[io_sweep.BUFFER], 4),
               route_log=digest(folder/"edit.log"), proof=proof, cold=oe_reset.cold(net, work),
               connectivity=oe_reset.compare(antenna/hc.NET, net, proof), timing=timing, windows=w,
               launch=oe_waveforms.structure(net)[2]["launch"])
    row["stress"] = margins.collect(folder/"stress", hc.prefill_ref(row, oe.read(BASE)))
    row["paths"] = targeted_slacks(folder/"stress", ranking)
    row["coupling"] = coupling(folder/"tt_um_lanes.nom.spef")
    return row


def logic(record, baseline, n):
    net = record["windows"]["netlist_sha256"]
    proof = record["proof"]
    require(record["cold"] == dict(baseline["cold"], netlist_sha256=net)
            and proof["netlist_sha256"] == net and oe_review.hashes([proof["cone_sha256"]])
            and all(proof[k] == baseline["proof"][k] for k in ("guards", "guard_equivalence",
                    "reset_and_disable", "stuck_enable_rejected", "library_sha256", "cuts", "free_inputs")),
            "different reset proof or first-edge behavior")
    extra = baseline["connectivity"]["added"].copy()
    extra[hc.DELAY] += n-1
    extra[io_sweep.BUFFER] += 1
    require(record["connectivity"] == dict(baseline["connectivity"], added=extra, repaired_sha256=net),
            "unexpected functional or delay wiring")


def validate(data):
    base, ranking = oe.read(BASE), data["ranked"]
    hold_final.validate(base)
    require(data["sources"] == sources() and data["reference"] == digest(BASE)
            and data["database"] == joint.PARENT == base["database"]
            and data["level"] == "pre-fill incremental routing" and data["release"] is False
            and oe_rebuild.fingerprint(ranking) == RANKED, "wrong experiment source or rankings")
    trials = data["trials"]
    require([(r["name"], r["cutoff_ps"]) for r in trials] == list(joint.TRIALS.items()), "incomplete joint trials")
    # The last two trials change only placement. Their logic should match.
    control = data["placement"]
    before, after = trials[-2:]
    require(len({t["windows"]["netlist_sha256"] for t in [base, *trials[:3]]}) == 4
            and after["targets"] == before["targets"] and control["moves"] == MOVES
            and control["components"] == 39715 and len(set(control["layouts"])) == 2
            and oe_review.hashes([*control["layouts"], control["powered_netlist"]])
            and after["windows"]["netlist_sha256"] == before["windows"]["netlist_sha256"]
            and after["proof"] == before["proof"] and after["connectivity"] == before["connectivity"]
            and {k: r["coupled_ff"] for k, r in before["coupling"].items()}
                == {"net18502": 0.715248, "_06061_": 0.394385}
            and all(r["coupled_ff"] == 0 for r in after["coupling"].values()), "wrong placement control")
    for get in (lambda t: t["database"], lambda t: t["windows"]["spef_sha256"]):
        require(len({get(t) for t in [base, *trials]}) == len(trials)+1, "reused layout or timing inputs")
    for row in trials:
        cutoff, w = row["cutoff_ps"], row["windows"]
        targets = joint.targets(ranking, cutoff)
        require(row["targets"] == targets and row["extra_area_um2"] == round((len(targets)-1)*16.3296+14.5152, 4)
                and w["variant"] == base["windows"]["variant"] and set(row["timing"]) == set(pw.CORNERS)
                and oe_review.hashes([row["database"], row["route_log"], w["spef_sha256"], w["netlist_sha256"]]),
                "inconsistent trial")
        require(set(row["coupling"]) == {"net18502", "_06061_"} and
                all(row["coupling"][k]["target"] == n and
                    0 <= row["coupling"][k]["coupled_ff"] < row["coupling"][k]["total_ff"] < 100
                    for k, n in (("net18502", 65298), ("_06061_", 64559))), "wrong coupling data")
        logic(row, base, len(targets))
        oe_review.pins(w, row["launch"])
        for c, result in row["timing"].items():
            require(type(result["violations"]) is int and result["violations"] >= 0
                    and oe_review.hashes([result["log"]]) and all(w["corners"][c][k] == base["windows"]["corners"][c][k]
                    for k in ("sram_sha256", "cells_sha256")), "bad STA result")
        margins.validate(row["stress"], hc.prefill_ref(row, base))
        check_slacks(row["paths"], ranking, row["stress"])
    require(data["selected"] == select(trials, base), "stale selection")


def collect(parent, raw, root, powered, antenna, work):
    ranking = joint.ranked(raw)
    require(digest(parent/"rerouted.odb") == joint.PARENT, "wrong checkpoint 09 database")
    trials = [measure(root/name, powered, antenna, ranking, name, work/name) for name in joint.TRIALS]
    return compare(trials, ranking, root)


def compare(trials, ranking, root):
    data = dict(reference=digest(BASE), database=joint.PARENT, ranked=ranking, sources=sources(),
                placement=placement_control(root/"j10", root/"aligned"),
                level="pre-fill incremental routing", release=False, trials=trials,
                selected=select(trials, oe.read(BASE)))
    validate(data)
    return data


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for field in ("parent", "raw", "root", "powered", "antenna", "work"):
        cli.add_argument(field, type=Path)
    args = cli.parse_args()
    report = collect(args.parent, args.raw, args.root, args.powered, args.antenna, args.work)
    oe.save(args.work/"joint-trials.json", report)
    print("Selected trial", report["selected"])
