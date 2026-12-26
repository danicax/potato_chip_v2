"""Qualify the selected delay edit through fill, extraction and final-gate replay."""
from argparse import ArgumentParser
from pathlib import Path

from experiments import registered_oe as oe
from physical import (hold_compare as hc, loads, margins, oe_arrivals, oe_chain, oe_loads,
                      oe_protocols, oe_reset, oe_review as review, oe_waveforms as wave,
                      pin_windows as pw, verify_route as vr)
from physical.loads import require
from v2 import gate_matrix
from v2.physical import ROOT, digest


def selection():
    base = oe.read(ROOT/"evidence/oe-route.json")
    report = oe.read(ROOT/"evidence/hold-comparison.json")
    review.validate(base)
    hc.validate(report, base)
    require(report["selected"] is not None, "no qualifying trial")
    winner, = [r for r in report["trials"] if r["name"] == report["selected"]]
    return base, winner


def audit_paths(paths, corners, stress):
    require(set(paths) == set(corners), "missing corner")
    for c, reports in paths.items():
        require(set(reports) == {"setup", "hold"}, "missing timing analysis")
        for edge, row in reports.items():
            baseline = margins.point(stress, c.split("_")[1], 250)[edge]
            require(row["paths"] == 1000 and review.hashes([row["report_sha256"]])
                    and abs(row["worst_ns"] - corners[c][edge+"_ns"]) <= 0.00000051
                    and row["start"] and row["end"] and baseline["violations"] == 0,
                    "wrong worst path or stale timing report")
            # The uncertainty grid is a separate OpenSTA run with one path per
            # endpoint. Cross-check short-path counts between the two reports.
            for ps in (50, 100):
                n = margins.point(stress, c.split("_")[1], 250+ps)[edge]["violations"]
                require(row[f"below_{ps}ps"] == min(n, row["paths"]), "short path count disagrees")


def validate(data):
    ref, chosen = selection()
    route, window, timed = data["route"], data["windows"], data["waveforms"]
    net, corners = route["hashes"]["nl"], route["corners"]
    require(data["checker"] == digest(Path(__file__)) and data["sources"] == review.sources()
            and data["manifest_sha256"] == review.MANIFEST and data["config_sha256"] == review.CONFIG
            and data["comparison"] == digest(ROOT/"evidence/hold-comparison.json")
            and data["selected"] == chosen["name"] and data["database"] == chosen["database"]
            and data["independent_rebuild"] is False and data["silicon_signoff"] is False,
            "different candidate, flow, or unsupported claim")
    counters = [*vr.COUNTS, *(k for k in data["metrics"] if "_vio__count" in k)]
    require(set(data["metrics"]) == set(ref["metrics"]) and
            all(type(data["metrics"][k]) is int and data["metrics"][k] == 0 for k in counters)
            and corners == vr.metrics(data["metrics"], 3) and route["level"] == "routed checks"
            and route["prechecks"] == len(vr.CHECKS) and route["variant"] == window["variant"] == ref["route"]["variant"]
            and set(route["hashes"]) == {"nl", "gds", "lef"}
            and review.hashes([*route["hashes"].values(), data["precheck_sha256"], data["power_netlist"],
                               window["spef_sha256"]]), "missing physical checks")
    require(net not in (ref["route"]["hashes"]["nl"], chosen["windows"]["netlist_sha256"])
            and route["hashes"]["gds"] != ref["route"]["hashes"]["gds"]
            and data["precheck_sha256"] != ref["precheck_sha256"]
            and window["spef_sha256"] not in (ref["windows"]["spef_sha256"], chosen["windows"]["spef_sha256"])
            and all(data[k]["netlist_sha256"] == net for k in
                    ("cold", "proof", "waveforms", "windows", "gates", "firmware")), "stale final inputs")
    require(data["connectivity"] == dict(chosen["connectivity"], repaired_sha256=net)
            and data["supply_terminals"] == 88+2*len(chosen["targets"]), "unexpected signal or supply change")
    for k in ("cold", "gates", "firmware"):
        require(data[k] == dict(ref[k], netlist_sha256=net), "different final replay " + k)
    require(data["proof"] == dict(chosen["proof"], netlist_sha256=net), "different final reset cone")
    require(timed["launch"] == chosen["launch"] and all(timed[k] == ref["waveforms"][k] for k in
            ("capture_sha256", "launch_sha256", "paths", "coverage")), "changed gate behavior")
    review.pins(window, timed["launch"])
    review.waveforms(timed, data["sdf"], oe.read(ROOT/"evidence/oe-preflight.json"))
    require(len(data["arrivals_ps"]) == len(wave.TRIALS), "missing path times")
    for row, times in zip(timed["rows"], data["arrivals_ps"]):
        oe_arrivals.verify(row, times)
    oe_loads.validate(data["loads"], window, corners)
    rows = data["loads"]["rows"]
    require(data["loads"]["libraries"] == ref["loads"]["libraries"] and
            all(loads.passes(row, 350) for row in rows if max(row["data_ff"], row["enable_ff"]) <= 12)
            and any(not loads.passes(row) for row in rows if row["data_ff"] == 384), "load sweep failed")
    stress = data["stress"]
    margins.validate(stress, data)
    audit_paths(data["path_reports"], corners, stress)
    require(hc.select([dict(chosen, timing={c: dict(t, violations=0) for c, t in corners.items()})], ref)
            == chosen["name"], "lost margin after fill")
    require(all(margins.point(stress, c.split("_")[1], 300)[e]["worst_ns"] > 0
                for c in corners for e in ("setup", "hold"))
            and margins.point(stress, "fast", 310)["hold"]["violations"] == 18
            and margins.point(stress, "fast", 300, 600)["hold"]["violations"] == 6,
            "missing 300 ps pass or stress failure controls")


def replay(final, before, checks):
    net = final/"nl"/review.NET
    for path, folder in ((before, "pre-repair"), (net, "reset")):
        oe_reset.prove(path, checks/folder)
        oe_reset.cold(path, checks/folder)
    oe.save(checks/"gates.json", gate_matrix.replay(net, "zero-delay final gates, behavioral SRAM"))
    oe_protocols.run(net, checks/"firmware")
    wave.run(final, checks/"waveforms")


def collect(powered, antenna, postfill, checks, stress, *, repeat=False):
    ref, chosen = selection()
    require(digest(powered/"rerouted.odb") == ref["chain"]["databases"]["powered"], "wrong parent")
    finish = postfill/"finish"
    final = finish/"runs/wokwi/final"
    net = final/"nl"/review.NET
    config = review.check_package(finish)
    require(config == review.check_package(powered/"finish"), "changed configuration")
    for name in ("rerouted.odb", "rerouted.def", review.NET, oe_chain.PNL, "edit.log"):
        require(digest(postfill/name) == digest(finish/"input"/name), "wrong fill input " + name)
    require(digest(postfill/review.NET) == chosen["windows"]["netlist_sha256"]
            and digest(postfill/"rerouted.odb") == chosen["database"], "unrelated pre-fill trial")
    # Wall time and memory make the router log run-specific. A repeat must
    # have its own clean log and the same database, recipe and checked nets.
    require((digest(postfill/"edit.log") != chosen["route_log"]) == repeat, "wrong trial log")
    oe_chain.final_count(postfill)
    log = (postfill/"edit.log").read_text()
    require((postfill/"rerouted.drc").stat().st_size == 0 and
            all(f"Found 0 {kind} violations." in log for kind in ("net", "pin")) and
            all(f"All shapes on net {rail} are connected." in log for rail in oe_chain.SUPPLIES.values()),
            "incomplete delay edit")
    require(int((postfill/"threshold-ps").read_text()) == chosen["threshold_ps"] and
            digest(postfill/"hold.sh") == digest(hc.SCRIPTS/"hold.sh") and
            (postfill/"hold.tcl").read_text() == (hc.balanced.recipe() if chosen["name"] == "balanced"
                                                 else (hc.SCRIPTS/"hold.tcl").read_text()), "wrong recipe")
    pnl = final/"pnl"/oe_chain.PNL
    old = (powered/oe_chain.PNL).read_text()
    for path in (postfill/oe_chain.PNL, pnl):
        text = path.read_text()
        require(oe_chain.diode_ports(old) == oe_chain.diode_ports(text), "altered diode connections")
        hc.verify_insertion(old, text, chosen["targets"], chosen["name"] == "balanced", powered=True)
    hc.verify_insertion((powered/review.NET).read_text(), net.read_text(),
                        chosen["targets"], chosen["name"] == "balanced")
    route = vr.verify(finish)
    require(route == oe.read(finish/"check/route.json"), "stale route report")
    del route["pending"]
    raw = oe.read(final/"metrics.json")
    data = dict(selected=chosen["name"], comparison=digest(ROOT/"evidence/hold-comparison.json"),
                checker=digest(Path(__file__)), config_sha256=config, sources=review.sources(),
                route=route, metrics={k: raw[k] for k in ref["metrics"]},
                database=digest(postfill/"rerouted.odb"), power_netlist=digest(pnl),
                supply_terminals=2*(len(oe_chain.diode_ports(old))+len(chosen["targets"])),
                manifest_sha256=digest(finish/"source.sha256"), precheck_sha256=digest(finish/"check/precheck.xml"),
                independent_rebuild=False, silicon_signoff=False, sdf={})
    for corner in pw.CORNERS:
        sdf, = (final/"sdf"/("nom_"+corner)).glob("*.sdf")
        data["sdf"][corner] = digest(sdf)
    for key, name in (("windows", "windows/windows"), ("loads", "loads/loads"), ("proof", "reset/reset"),
                      ("cold", "reset/cold"), ("gates", "gates"), ("firmware", "firmware/firmware-gates"),
                      ("waveforms", "waveforms/waveforms")):
        data[key] = oe.read(checks/(name+".json"))
    require(digest(final/"spef/nom/tt_um_lanes.nom.spef") == data["windows"]["spef_sha256"], "stale SPEF")
    require(all(data["waveforms"][k] == v for k, v in wave.structure(net)[2].items()), "wrong launch tree")
    control = oe_chain.negative_control(antenna, checks)
    require(control == ref["control"], "lost pre-repair counterexample")
    review.check_raw(checks, dict(data, control=control))
    data["path_reports"] = review.path_reports(finish, route["corners"])
    data["connectivity"] = oe_reset.compare(antenna/review.NET, net, data["proof"])
    data["arrivals_ps"] = oe_arrivals.audit(final, checks/"waveforms", data["waveforms"])
    data["stress"] = margins.collect(stress, data)
    validate(data)
    return data


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for field in ("powered", "antenna", "postfill", "checks", "stress", "output"):
        cli.add_argument(field, type=Path)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.replay:
        replay(args.postfill.resolve()/"finish/runs/wokwi/final", args.antenna.resolve()/review.NET,
               args.checks.resolve())
    result = collect(args.powered, args.antenna, args.postfill, args.checks, args.stress)
    oe.save(args.output, result)
    print(result["selected"], result["route"]["corners"])
