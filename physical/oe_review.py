"""Check one registered G3 route against its physical and functional evidence."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import re

from experiments import registered_oe as oe
from physical import oe_arrivals, oe_chain, oe_loads, oe_preflight, oe_protocols, oe_reset, oe_waveforms as wave
from physical import loads, pin_windows as pw, verify_route as vr
from v2 import gate_matrix
from v2.physical import ROOT, digest

check = oe.require
MANIFEST = "9bc2b53336a12e7bcf64d2504ac7a69b7bcd69c79b7d487a2a63b2d38a49c929"
NET = "tt_um_lanes.nl.v"
CONFIG = {"user_config.json": "577e19298d6666e59065deed38e8d6e3284ed661e167e6d788bb523c30d722f8",
          "config_merged.json": "d22c778932c3d735bca3690ac15f2fe4c1d8f4ccb016380c3ea0f2645cdf3be2"}


def check_package(base):
    manifest = base/"source.sha256"
    check(digest(manifest) == MANIFEST, "wrong registered G3 package")
    for line in manifest.read_text().splitlines():
        wanted, name = line.split("  ", 1)
        check(digest(base/name) == wanted, "changed package input " + name)
    config = {name: digest(base/"src"/name) for name in CONFIG}
    check(config == CONFIG, "changed Tiny Tapeout configuration")
    return config


def sources():
    return {**gate_matrix.sources(), **oe_preflight.inputs(),
            **{str(p.relative_to(ROOT)): digest(p) for p in (
                Path(__file__).resolve(), Path(oe_protocols.__file__).resolve(),
                Path(vr.__file__).resolve(), Path(oe_arrivals.__file__).resolve(), ROOT/"physical/oe_bundle.py",
                ROOT/"v2/spi_modes.py", ROOT/"v2/fast_profiles.py")}}


def hashes(values):
    return all(re.fullmatch("[a-f0-9]{64}", v) for v in values)


def pins(window, launch):
    """Join every OpenSTA endpoint to the independently traced netlist driver."""
    check(set(window["corners"]) == set(pw.CORNERS) and window["level"] == "routed gates, nominal SPEF"
          and window["constraints_sha256"] == digest(ROOT/"physical/src/signoff.sdc")
          and window["checker_sha256"] == digest(Path(pw.__file__)), "wrong pin analysis")
    check(set(launch) == set(wave.OUTPUTS) and len(set(launch.values())) == 14, "expected 14 registers")
    for corner in window["corners"].values():
        check(not corner["by_launch"] and [p["pin"] for p in corner["pins"]] == list(range(7)),
              "missing registered pins")
        for i, p in enumerate(corner["pins"]):
            expected = {key: launch[f"uio_{port}[{i}]"] for key, (port, _, _) in pw.EDGES.items()}
            check(p["launch"] == expected, "STA startpoint is not the traced register")
            check(set(p["arrivals_ns"]) == set(expected)
                  and all(0 < t < pw.PERIOD for t in p["arrivals_ns"].values())
                  and all(p[k] == v for k, v in pw.margins(p["arrivals_ns"]).items()),
                  "invalid pin timing")
            check(p["turn_on_ns"] > 0.35 and p["release_if_held_one_cycle_ns"] > 0.35,
                  "unsafe enable ordering")


def waveforms(data, sdf, preflight):
    check(data["models"] == preflight["models"] and data["coverage"] == preflight["coverage"]
          and hashes([data["capture_sha256"], data["launch_sha256"]]), "different pin stimuli or models")
    check(set(data["paths"]) == set(wave.OUTPUTS) and all(
        re.fullmatch("buf_(1|2|4|8|16)|dlygate4sd3_1", model)
        for path in data["paths"].values() for model in path), "unexpected logic after launch")
    check([(r["corner"], r["column"]) for r in data["rows"]] == wave.TRIALS
          and set(sdf) == set(pw.CORNERS) and hashes(sdf.values()) and len(set(sdf.values())) == 3,
          "incomplete delay grid")
    for row in data["rows"]:
        check(row["sdf_sha256"] == sdf[row["corner"]] and row["links"] == data["cells"] + 14
              and hashes([row["source_sha256"], row["trace_sha256"]]), "incomplete routed path")
        check(row["nonpositive"] == 0 and row["simultaneous"] == 168 and row["releases"] == 672
              and row["events"] == 2072 and 0 < row["minimum_gap_ps"] < 20833
              and 0 <= row["worst_transition"] < data["coverage"]["transitions"]
              and 0 < row["first_disable_ps"] <= row["last_disable_ps"] <= row["last_change_ps"] < 20833,
              "bad handoff or missing events")


def validate(data):
    route, window, timed = data["route"], data["windows"], data["waveforms"]
    check(data["sources"] == sources() and data["manifest_sha256"] == MANIFEST and data["config_sha256"] == CONFIG
          and route["variant"] == window["variant"] == dict(name=oe.NAME, groups=3,
              rtl_sha256=sha256(oe.design().encode()).hexdigest()), "unrelated registered source")
    check(route["corners"] == vr.metrics(data["metrics"], 3) and route["prechecks"] == len(vr.CHECKS)
          and route["level"] == "routed checks" and set(route["hashes"]) == {"nl", "gds", "lef"}
          and hashes(route["hashes"].values()) and hashes([data["precheck_sha256"], window["spef_sha256"]]),
          "missing physical checks")
    check_paths(data["path_reports"], route["corners"])
    net = route["hashes"]["nl"]
    check(all(data[k]["netlist_sha256"] == net for k in
              ("cold", "proof", "waveforms", "windows", "gates", "firmware")), "mixed netlists")
    pins(window, timed["launch"])
    oe_loads.validate(data["loads"], window, route["corners"])
    rows = data["loads"]["rows"]
    check(all(loads.passes(r, 350) for r in rows if max(r["data_ff"], r["enable_ff"]) <= 12),
          "lost the 350 ps margin at light loads")
    check(any(not loads.passes(r) for r in rows if r["data_ff"] == 384),
          "missing heavy-load negative control")
    ref = oe.read(ROOT/"evidence/oe-preflight.json")
    waveforms(timed, data["sdf"], ref)
    check(len(data["arrivals_ps"]) == len(wave.TRIALS), "missing path sums")
    for row, times in zip(timed["rows"], data["arrivals_ps"]):
        oe_arrivals.verify(row, times)
    p, cold, conn = data["proof"], data["cold"], data["connectivity"]
    check(p["guards"] == oe_preflight.GUARDS and p["guard_equivalence"] is True
          and p["stuck_enable_rejected"] is True and p["reset_and_disable"] is True
          and all(p[k] == ref["repaired"]["proof"][k] for k in ("library_sha256", "cuts", "free_inputs"))
          and hashes([p["cone_sha256"]]), "invalid reset proof")
    check(cold["unknown_first"] == 0 and cold["rows"] == ref["repaired"]["cold"]["rows"]
          and cold["harness_sha256"] == ref["repaired"]["cold"]["harness_sha256"], "first-edge reset failure")
    check(conn["repaired_sha256"] == net and conn["guards"] == ref["connectivity"]["guards"]
          and conn["checker_sha256"] == digest(Path(oe_reset.connectivity.__file__))
          and conn["original_sha256"] == data["base_netlist_sha256"] != net
          and conn["added"] == {"sg13cmos5l_dlygate4sd3_1": 41, "sg13cmos5l_buf_8": 2,
                                "sg13cmos5l_buf_4": 5},
          "inconsistent terminal comparison")
    oe_chain.validate(data["chain"], conn)
    control = data["control"]
    cmp, orig = control["proof"], control["cold"]
    check(cmp["netlist_sha256"] == orig["netlist_sha256"] == data["base_netlist_sha256"]
          and not cmp["guards"] and cmp["reset_and_disable"] is True and cmp["stuck_enable_rejected"] is True
          and orig["rows"] == ref["original"]["cold"]["rows"] and orig["unknown_first"] == 9,
          "lost routed reset counterexample")
    check(set(control["before"]) == set(pw.CORNERS) and
          all(row["turn_on_ns"] < 0 and row["electrical"] > 0 for row in control["before"].values()) and
          min(row["hold_ns"] for row in control["before"].values()) < 0, "lost timing control")
    gates = oe.read(ROOT/"evidence/gate-matrix.json")["results"]["extended"]
    check(all(data["gates"][k] == gates[k] for k in ("stimulus_sha256", "frames", "clocks")), "gate replay")
    fw = data["firmware"]
    check([fw[k] for k in ("clocks", "packets", "requests", "status_queries")] == [51028, 512, 130, 12]
          and fw["stimulus_sha256"] == sha256(oe_protocols.vectors()[0]).hexdigest()
          and hashes([fw["output_sha256"]]), "firmware replay")
    check(data["silicon_signoff"] is False and data["independent_rebuild"] is False, "unverified claim")


def path_summary(text, delay, slack, size=1000):
    """Recompute the minimum and count small margins in a full OpenSTA path report."""
    blocks = text.split("\nStartpoint: ")[1:]
    check(len(blocks) == size and "(VIOLATED)" not in text, "incomplete or failing path report")
    rows = []
    for block in blocks:
        launch = block.split(None, 1)[0]
        endpoint, = re.findall(r"^Endpoint: (\S+)", block, re.M)
        kind, = re.findall(r"^Path Type: (\S+)", block, re.M)
        value, = re.findall(r"^\s*(-?\d+\.\d+)\s+slack \(MET\)$", block, re.M)
        check(kind == delay and float(value) > 0, "bad timing path")
        rows.append((float(value), launch, endpoint))
    worst, start, end = min(rows)
    check(abs(worst-slack) <= 0.00000051, "path report disagrees with metrics")
    return dict(paths=len(rows), start=start, end=end, worst_ns=worst,
                below_50ps=sum(t < 0.05 for t, _, _ in rows),
                below_100ps=sum(t < 0.1 for t, _, _ in rows))


def path_reports(finish, corners):
    root, = (finish/"runs/wokwi").glob("*-openroad-stapostpnr")
    result = {}
    for c, slacks in corners.items():
        result[c] = {}
        for edge, delay in (("setup", "max"), ("hold", "min")):
            path = root/c/(delay+".rpt")
            summary = path_summary(path.read_text(), delay, slacks[edge+"_ns"])
            result[c][edge] = dict(report_sha256=digest(path), **summary)
    return result


def check_paths(paths, corners):
    check(set(paths) == set(corners), "incomplete STA corners")
    for c, reports in paths.items():
        check(set(reports) == {"setup", "hold"}, "incomplete STA coverage")
        for edge, row in reports.items():
            check(hashes([row["report_sha256"]]) and row["paths"] == 1000 and row["start"] and row["end"]
                  and abs(row["worst_ns"] - corners[c][edge+"_ns"]) <= 0.00000051
                  and 0 <= row["below_50ps"] <= row["below_100ps"] <= row["paths"]
                  and (row["below_50ps"] > 0) == (row["worst_ns"] < 0.05)
                  and (row["below_100ps"] > 0) == (row["worst_ns"] < 0.1), "stale critical paths")
    hold, setup = paths["nom_fast_1p32V_m40C"]["hold"], paths["nom_slow_1p08V_125C"]["setup"]
    check((hold["start"], hold["end"], hold["below_50ps"], hold["below_100ps"]) ==
          ("_64568_", "_64571_", 4, 190) and (setup["start"], setup["end"]) == ("sram1", "_64587_"),
          "review changed critical paths for this placement")


def check_raw(work, data):
    """Reject summaries copied from another run or edited after measurement."""
    for c, corner in data["windows"]["corners"].items():
        log = work/"windows"/(c+".log")
        check(digest(log) == corner["log_sha256"] and pw.parse(log.read_text()) == corner["pins"],
              "stale nominal STA output")
    for row in data["loads"]["rows"]:
        name = f'{row["corner"]}_{row["data_ff"]}_{row["enable_ff"]}'
        log, script = [work/"loads"/(name+ext) for ext in (".log", ".tcl")]
        check(digest(log) == row["log_sha256"] and digest(script) == row["script_sha256"],
              "stale load sweep")
        check(all(row[k] == v for k, v in loads.parse(log.read_text()).items()),
              "load measurement disagrees with log")
    for folder, proof in (("reset", data["proof"]), ("pre-repair", data["control"]["proof"])):
        directory = work/folder
        text = (directory/"reset.log").read_text()
        check(digest(directory/"proof.v") == proof["cone_sha256"] and
              digest(directory/"cells.lib") == proof["library_sha256"] and
              text.count("model found: FAIL!") == text.count("no model found: SUCCESS!") == 1,
              "incomplete SAT proof or negative control")
    check(digest(work/"firmware/out") == data["firmware"]["output_sha256"], "stale protocol replay")


def collect(base, guides, detour, short, antenna, repair, powered, work):
    """Reopen the raw GDS, LVS, power and timing files before accepting a replay."""
    finish = powered/"finish"
    config = check_package(base)
    check(config == check_package(finish), "signoff configuration changed")
    route = vr.verify(finish)
    check(route == oe.read(finish/"check/route.json"), "stale raw route audit")
    del route["pending"]  # The individual checks below supersede the generic work list.
    final = finish/"runs/wokwi/final"
    net = final/"nl"/NET
    before = antenna/NET
    m = oe.read(final/"metrics.json")
    keys = [*vr.COUNTS, "design__instance__count__class:macro", "design__die__bbox"]
    keys += [f"timing__{edge}{suffix}__corner:{c}" for c in vr.CORNERS
             for edge in ("setup", "hold") for suffix in ("__ws", "_vio__count")]
    data = dict(route=route, metrics={k: m[k] for k in keys}, sources=sources(), config_sha256=config,
                manifest_sha256=digest(finish/"source.sha256"), base_netlist_sha256=digest(before),
                precheck_sha256=digest(finish/"check/precheck.xml"), silicon_signoff=False,
                independent_rebuild=False, sdf={})
    for corner in pw.CORNERS:
        sdf, = (final/"sdf"/("nom_"+corner)).glob("*.sdf")
        data["sdf"][corner] = digest(sdf)
    for key, name in (("windows", "windows/windows"), ("loads", "loads/loads"), ("proof", "reset/reset"),
                      ("cold", "reset/cold"), ("gates", "gates"), ("firmware", "firmware/firmware-gates"),
                      ("waveforms", "waveforms/waveforms")):
        data[key] = oe.read(work/(name+".json"))
    check(digest(final/"spef/nom/tt_um_lanes.nom.spef") == data["windows"]["spef_sha256"], "stale SPEF")
    check(all(data["waveforms"][k] == v for k, v in wave.structure(net)[2].items()), "wrong launch tree")
    data["arrivals_ps"] = oe_arrivals.audit(final, work/"waveforms", data["waveforms"])
    data["path_reports"] = path_reports(finish, route["corners"])
    data["control"] = oe_chain.negative_control(antenna, work)
    check_raw(work, data)
    data["chain"] = oe_chain.collect(base, guides, detour, short, antenna, repair, powered)
    data["connectivity"] = oe_reset.compare(before, net, data["proof"])
    validate(data)
    oe.save(work/"oe-route.json", data)
    print(route["corners"], data["connectivity"])


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for field in ("base", "guides", "detour", "short", "antenna", "repair", "powered", "work"):
        cli.add_argument(field, type=Path)
    cli.add_argument("--replay", action="store_true", help="run all gate tests on the repaired netlist first")
    args = cli.parse_args()
    if args.replay:
        final = args.powered.resolve()/"finish/runs/wokwi/final"
        net = final/"nl"/NET
        work = args.work.resolve()
        before = args.antenna.resolve()/NET
        oe_reset.prove(before, work/"pre-repair")
        oe_reset.cold(before, work/"pre-repair")
        oe_reset.prove(net, work/"reset")
        oe_reset.cold(net, work/"reset")
        oe.save(work/"gates.json", gate_matrix.replay(net, "zero-delay final gates, behavioral SRAM"))
        oe_protocols.run(net, work/"firmware")
        wave.run(final, work/"waveforms")
    collect(args.base, args.guides, args.detour, args.short, args.antenna, args.repair, args.powered, args.work)
