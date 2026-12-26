"""Check whether a small delay edit closes the ±7.5% hold test on the winning route."""
from argparse import ArgumentParser
from pathlib import Path
import re

from experiments import io_sweep, registered_oe as oe
from physical import (hold_compare as hc, joint_final, joint_review, margins, oe_chain,
                      oe_reset, oe_review as review, sram_trials as trials)
from physical.loads import require
from physical.oe_rebuild import fingerprint
from physical.oe_margin import sram_guard as guard
from v2.physical import ROOT, digest

REPORT = ROOT/"evidence/sram-protection.json"
# All selected D pins and their fast hold and slow setup paths, before the edit.
RANKING = "8341546abf4292c003ee7494b3def53f5da5769c71a14911368f51e0ca9d449e"


def reference():
    placements = oe.read(guard.REPORT)
    trials.validate(placements)
    return placements, guard.winner(), oe.read(trials.BASE)


def targets(ranked):
    return [r["target"] for r in ranked]


def wiring(powered, net, pnl, ranked):
    previous = joint_final.selected()[2]["targets"]
    joint_review.verify_netlists(powered, net, pnl, previous+targets(ranked))


def verify_edit(parent, edit, powered, ranked):
    selected = guard.winner()
    require(digest(parent/"rerouted.odb") == selected["database"]
            and digest(parent/"rerouted.def") == selected["def"], "not the winning placement")
    require(guard.ranking(parent/"stress", selected["stress"]) == ranked, "wrong delay selection")
    shell, tcl = guard.recipe(selected["database"], ranked)
    require((edit/"hold.tcl").read_text() == tcl and (edit/"hold.sh").read_text() == shell
            and (edit/"threshold-ps").read_text() == f"{guard.CUTOFF_PS}\n", "wrong guard recipe")
    log = (edit/"edit.log").read_text()
    oe_chain.final_count(edit)
    require((edit/"rerouted.drc").stat().st_size == 0
            and "Hold targets "+" ".join(map(str, targets(ranked)))+"\n" in log
            and all(f"Found 0 {w} violations." in log for w in ("pin", "net"))
            and all(f"All shapes on net {r} are connected." in log for r in oe_chain.SUPPLIES.values()),
            "unclean delay routing")
    def components(folder):
        section = (folder/"rerouted.def").read_text().split("\nCOMPONENTS ")[1].split("END COMPONENTS")[0]
        header, *rows = section.splitlines()
        require(len(rows) == len(set(rows)) and header == f"{len(rows)} ;", "missing or duplicated DEF components")
        return set(rows)
    old, new = components(parent), components(edit)
    require(old < new and len(old) == 39715 and len(new-old) == len(ranked), "moved existing cell")
    for cell in new-old:
        match = re.fullmatch(r"    - eco_margin(\d+) "+hc.DELAY+r" \+ PLACED \( \d+ \d+ \) \w+ ;", cell)
        require(match and int(match[1]) in targets(ranked), "unexpected new component")
    wiring(powered, edit/review.NET, edit/oe_chain.PNL, ranked)


def watched(raw, stress, ranked):
    h, s = guard.paths(raw, stress)
    result = []
    for i in targets(ranked):
        k = f"_{i}_/D"
        result.append(dict(target=i, hold_ns=h[k][0], setup_ns=s[k][0], start=h[k][1], setup_start=s[k][1]))
    return result


def qualifies(stress, previous):
    minimum = joint_review.minimum
    return (all(minimum(stress, ps, bp, edge) > 0 for ps, bp in ((310, 500), (300, 600), (300, 750))
                for edge in ("setup", "hold"))
            and minimum(stress, 250, 500, "setup") >= minimum(previous, 250, 500, "setup")-.001
            and minimum(stress, 250, 500, "hold") >= minimum(previous, 250, 500, "hold"))


def check_paths(record, ranked, monitored):
    stress = record["stress"]
    rows = record["protected"]
    require(targets(rows) == targets(ranked), "missing protected endpoints")
    for edge, c in (("hold", "fast"), ("setup", "slow")):
        worst = margins.point(stress, c, 300, 750)[edge]
        for r in rows:
            if worst["end"] == f'_{r["target"]}_/D':
                require(r[edge+"_ns"] == worst["worst_ns"] and
                        r["start" if edge == "hold" else "setup_start"] == worst["start"],
                        "incorrect limiting path")
        require(all(r["start"] and r["setup_start"] and worst["worst_ns"] <= r[edge+"_ns"] < 20.833
                    for r in rows), "inconsistent protected endpoint")
    trials.validate_paths(record["paths"], monitored, stress)


def logic(record, base, count):
    net = record["windows"]["netlist_sha256"]
    added = base["connectivity"]["added"].copy()
    added[hc.DELAY] += count
    require(record["connectivity"] == dict(base["connectivity"], added=added, repaired_sha256=net)
            and record["cold"] == dict(base["cold"], netlist_sha256=net), "changed wiring or startup")
    proof = record["proof"]
    require(proof["netlist_sha256"] == net and review.hashes([proof["cone_sha256"]])
            and all(proof[k] == base["proof"][k] for k in ("cuts", "free_inputs", "guards", "guard_equivalence",
                    "reset_and_disable", "stuck_enable_rejected", "library_sha256")), "invalid reset proof")


def validate(data):
    report, selected, base = reference()
    ranked = data["ranked"]
    require(data["checker"] == digest(Path(__file__)) and data["driver"] == digest(Path(guard.__file__))
            and data["placements"] == digest(guard.REPORT) and data["parent"] == selected["database"]
            and data["database"] != data["parent"] and data["release"] is False
            and data["cutoff_ps"] == guard.CUTOFF_PS, "unrelated hold trial")
    require(fingerprint(ranked) == RANKING and len(set(targets(ranked))) == len(ranked)
            and sum(r["hold_ns"] < 0 for r in ranked) ==
            margins.point(selected["stress"], "fast", 300, 750)["hold"]["violations"]
            and min(r["hold_ns"] for r in ranked) == joint_review.minimum(selected["stress"], 300, 750, "hold")
            and all(r["setup_ns"] > 1 and r["hold_ns"] < guard.CUTOFF_PS/1000 for r in ranked)
            and data["area_um2"] == round(len(ranked)*16.3296, 4), "bad hold targets or cost")
    w = data["windows"]
    require(w["netlist_sha256"] != report["netlist"] and data["powered"] != report["powered"]
            and w["spef_sha256"] != selected["windows"]["spef_sha256"]
            and w["constraints_sha256"] == base["windows"]["constraints_sha256"]
            and review.hashes([data["database"], data["route_log"], data["powered"], w["netlist_sha256"],
                               w["spef_sha256"]]) and w["variant"] == base["route"]["variant"],
            "unrelated timing inputs")
    logic(data, base, len(ranked))
    review.pins(w, base["waveforms"]["launch"])
    require(set(data["timing"]) == set(selected["timing"]) and
            all(type(t["violations"]) is int and t["violations"] >= 0 and review.hashes([t["log"]])
                and all(w["corners"][c][k] == base["windows"]["corners"][c][k]
                        for k in ("sram_sha256", "cells_sha256"))
                for c, t in data["timing"].items()), "missing electrical check")
    margins.validate(data["stress"], hc.prefill_ref(data, base))
    check_paths(data, ranked, report["monitored"])
    passed = not any(t["violations"] for t in data["timing"].values()) and qualifies(data["stress"], selected["stress"])
    require(data["qualified"] is passed, "incorrect hold qualification")


def collect(parent, edit, powered, antenna, work):
    report, selected, base = reference()
    ranked = guard.ranking(parent/"stress", selected["stress"])
    verify_edit(parent, edit, powered, ranked)
    w = oe.read(edit/"trial/windows/windows.json")
    net = edit/review.NET
    require(digest(net) == w["netlist_sha256"] and digest(edit/"tt_um_lanes.nom.spef") == w["spef_sha256"],
            "incorrect guard timing inputs")
    proof = oe_reset.prove(net, work)
    data = dict(checker=digest(Path(__file__)), driver=digest(Path(guard.__file__)),
                placements=digest(guard.REPORT), parent=selected["database"], ranked=ranked,
                database=digest(edit/"rerouted.odb"), powered=digest(edit/oe_chain.PNL),
                route_log=digest(edit/"edit.log"), windows=w, timing=trials.timing(edit/"trial", w),
                cutoff_ps=guard.CUTOFF_PS, area_um2=round(len(ranked)*io_sweep.area_costs()[hc.DELAY], 4),
                proof=proof, cold=oe_reset.cold(net, work), connectivity=oe_reset.compare(antenna/review.NET, net, proof),
                paths=trials.affected(edit/"stress", report["monitored"]), release=False)
    stress = data["stress"] = margins.collect(edit/"stress", hc.prefill_ref(data, base))
    data["protected"] = watched(edit/"stress", stress, ranked)
    data["qualified"] = (not any(t["violations"] for t in data["timing"].values())
                         and qualifies(stress, selected["stress"]))
    validate(data)
    return data


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("parent", "edit", "powered", "antenna", "work"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    result = collect(args.parent.resolve(), args.edit.resolve(), args.powered.resolve(),
                     args.antenna.resolve(), args.work.resolve())
    oe.save(args.work/"sram-protection.json", result)
    print("Protected endpoints", len(result["ranked"]), "qualified", result["qualified"])
