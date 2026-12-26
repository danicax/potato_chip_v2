"""Final physical, timing and behavioral checks for the selected joint trial."""
from argparse import ArgumentParser
from pathlib import Path

from experiments import registered_oe as oe
from physical import (hold_final as hf, joint_grid as grid, joint_review as trials, loads,
                      margins, oe_arrivals, oe_chain, oe_loads, oe_reset, oe_review as review,
                      oe_waveforms as wave, pin_windows as pw, verify_route as vr)
from physical.loads import require
from v2.physical import ROOT, digest

COMPARISON = ROOT/"evidence/joint-trials.json"


def selected():
    report = oe.read(COMPARISON)
    trials.validate(report)
    require(report["selected"] is not None, "no eligible joint trial")
    winner, = [t for t in report["trials"] if t["name"] == report["selected"]]
    return oe.read(trials.BASE), report["ranked"], winner


def validate(data):
    base, ranking, winner = selected()
    route, w, timed = data["route"], data["windows"], data["waveforms"]
    net, corners = route["hashes"]["nl"], route["corners"]
    require(data["comparison"] == digest(COMPARISON) and data["checker"] == digest(Path(__file__))
            and data["sources"] == review.sources() and data["config_sha256"] == review.CONFIG
            and data["manifest_sha256"] == review.MANIFEST and data["silicon_signoff"] is False
            and data["selected"] == winner["name"] and data["database"] == winner["database"]
            and data["parent_database"] == base["database"], "unrelated final layout")
    m = data["metrics"]
    require(set(m) == set(base["metrics"]) and all(type(m[k]) is int and m[k] == 0
            for k in m if k in vr.COUNTS or "_vio__count" in k)
            and corners == vr.metrics(m, 3) and route["level"] == "routed checks"
            and route["variant"] == w["variant"] == base["route"]["variant"]
            and set(route["hashes"]) == {"gds", "lef", "nl"} and route["prechecks"] == len(vr.CHECKS)
            and review.hashes([*route["hashes"].values(), data["power_netlist"], data["edit_log"],
                               data["precheck_sha256"], w["spef_sha256"]]), "missing physical checks")
    require(net not in (base["route"]["hashes"]["nl"], winner["windows"]["netlist_sha256"])
            and w["spef_sha256"] not in (base["windows"]["spef_sha256"], winner["windows"]["spef_sha256"])
            and route["hashes"]["gds"] != base["route"]["hashes"]["gds"]
            and data["precheck_sha256"] != base["precheck_sha256"]
            and all(data[k]["netlist_sha256"] == net for k in
                    ("cold", "proof", "waveforms", "windows", "gates", "firmware")), "stale gate results")
    require(data["supply_terminals"] == base["supply_terminals"]+2*len(winner["targets"])
            and data["proof"] == dict(winner["proof"], netlist_sha256=net)
            and data["connectivity"] == dict(winner["connectivity"], repaired_sha256=net),
            "wiring or reset logic changed during fill")
    trials.logic(data, base, len(winner["targets"]))
    require(all(data[k] == dict(base[k], netlist_sha256=net) for k in ("firmware", "gates"))
            and timed["launch"] == winner["launch"] and all(timed[k] == base["waveforms"][k]
            for k in ("capture_sha256", "launch_sha256", "paths", "coverage")), "different gate behavior")
    review.pins(w, timed["launch"])
    review.waveforms(timed, data["sdf"], oe.read(ROOT/"evidence/oe-preflight.json"))
    require(len(data["arrivals_ps"]) == len(wave.TRIALS), "missing timed output paths")
    for row, times in zip(timed["rows"], data["arrivals_ps"]):
        oe_arrivals.verify(row, times)
    oe_loads.validate(data["loads"], w, corners)
    rows = data["loads"]["rows"]
    require(data["loads"]["libraries"] == base["loads"]["libraries"]
            and all(loads.passes(r, 350) for r in rows if max(r["data_ff"], r["enable_ff"]) <= 12)
            and any(not loads.passes(r) for r in rows if r["data_ff"] == 384), "lost load margin or control")
    stress = data["stress"]
    margins.validate(stress, data)
    hf.audit_paths(data["path_reports"], corners, stress)
    trials.check_slacks(data["paths"], ranking, stress)
    require(trials.qualifies(stress, base) and all(r["hold_ns"] > 0 and r["setup_ns"] > 0 for r in data["paths"])
            and margins.point(stress, "fast", 350)["hold"]["violations"] > 0
            and margins.point(stress, "slow", 250, 750)["setup"]["violations"] > 0,
            "lost joint margin or negative controls")
    fine = data["fine"]
    grid.validate(fine, stress)
    limiting = margins.point(fine, "slow", 300, 615)["setup"]
    require(all(trials.minimum(fine, 300, 610, e) > 0 for e in ("setup", "hold"))
            and trials.minimum(fine, 300, 620, "hold") > 0 and limiting["violations"] == 1
            and (limiting["start"], limiting["end"]) == ("sram1/A_DOUT[20]", "_64587_/D"),
            "changed setup boundary or missing SRAM failure control")


def collect(powered, antenna, parent, root, replay=False):
    base, ranking, winner = selected()
    edit, checks = root/"edit", root/"checks"
    finish = edit/"finish"
    final = finish/"runs/wokwi/final"
    net, pnl = final/"nl"/review.NET, final/"pnl"/oe_chain.PNL
    require(digest(parent/"rerouted.odb") == base["database"]
            and digest(edit/"rerouted.odb") == winner["database"]
            and digest(edit/review.NET) == winner["windows"]["netlist_sha256"], "wrong input to final layout")
    trials.verify_edit(edit, powered, ranking, winner["name"])
    for name in ("rerouted.odb", "rerouted.def", "edit.log", review.NET, oe_chain.PNL):
        require(digest(edit/name) == digest(finish/"input"/name), "different signoff input " + name)
    trials.verify_netlists(powered, net, pnl, winner["targets"])
    config = review.check_package(finish)
    require(config == review.check_package(powered/"finish"), "changed configuration")
    route = vr.verify(finish)
    require(route == oe.read(finish/"check/route.json"), "physical results disagree")
    del route["pending"]
    if replay:
        hf.replay(final, antenna/review.NET, checks)
    raw = oe.read(final/"metrics.json")
    data = dict(comparison=digest(COMPARISON), checker=digest(Path(__file__)), selected=winner["name"],
                sources=review.sources(), manifest_sha256=digest(finish/"source.sha256"), config_sha256=config,
                database=digest(edit/"rerouted.odb"), parent_database=digest(parent/"rerouted.odb"),
                route=route, metrics={k: raw[k] for k in base["metrics"]}, power_netlist=digest(pnl),
                supply_terminals=base["supply_terminals"]+2*len(winner["targets"]), edit_log=digest(edit/"edit.log"),
                precheck_sha256=digest(finish/"check/precheck.xml"), silicon_signoff=False, sdf={})
    for corner in pw.CORNERS:
        sdf, = (final/"sdf"/("nom_"+corner)).glob("*.sdf")
        data["sdf"][corner] = digest(sdf)
    for key, name in (("windows", "windows/windows"), ("loads", "loads/loads"), ("proof", "reset/reset"),
                      ("cold", "reset/cold"), ("gates", "gates"), ("firmware", "firmware/firmware-gates"),
                      ("waveforms", "waveforms/waveforms")):
        data[key] = oe.read(checks/(name+".json"))
    require(digest(final/"spef/nom/tt_um_lanes.nom.spef") == data["windows"]["spef_sha256"]
            and all(data["waveforms"][k] == v for k, v in wave.structure(net)[2].items()), "wrong loaded paths")
    control = oe_chain.negative_control(antenna, checks)
    require(control == oe.read(ROOT/"evidence/oe-route.json")["control"], "lost original control")
    review.check_raw(checks, dict(data, control=control))
    data["path_reports"] = review.path_reports(finish, route["corners"])
    data["connectivity"] = oe_reset.compare(antenna/review.NET, net, data["proof"])
    data["arrivals_ps"] = oe_arrivals.audit(final, checks/"waveforms", data["waveforms"])
    data["stress"] = margins.collect(root/"stress", data)
    data["fine"] = grid.collect(root/"fine", data["stress"])
    data["paths"] = trials.targeted_slacks(root/"stress", ranking)
    validate(data)
    return data


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("powered", "antenna", "parent", "root", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    result = collect(args.powered.resolve(), args.antenna.resolve(), args.parent.resolve(),
                     args.root.resolve(), args.replay)
    oe.save(args.output, result)
    print(result["route"]["corners"])
