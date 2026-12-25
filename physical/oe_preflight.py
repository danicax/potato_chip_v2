"""Reproduce the V2 registered G3 floorplan's four-state reset counterexample."""
from argparse import ArgumentParser
from pathlib import Path

from experiments import registered_oe as oe
from physical import oe_reset as reset, oe_waveforms as wave, release
from v2.physical import ROOT, digest, once

FLOORPLAN = "4c5d901e7c9bb0ed179d702cc75f1d23ce3b116e82787c7a4a06ce5ba3759aaa"
GUARDS = {"eco_guard0": 0, "eco_guard4": 4}
check = oe.require


def trial(net, dest):
    """Step 13 only. Routing changes these nets. Never edit the input."""
    check(digest(net) == FLOORPLAN and net.resolve() != dest.resolve(), "review the floorplan")
    data = net.read_text()
    for i, old in ((0, "_01281_"), (4, "_01399_")):
        label = f"eco_guard{i}"
        data = once(data, " wire _00000_;", f" wire {label}_n;\n wire _00000_;")
        data = once(data, f".D({old}),\n    .Q(uio_oe[{i}])", f".D({label}_n),\n    .Q(uio_oe[{i}])")
        data = once(data, "endmodule", f" {reset.GUARD} {label} "
                    f"(.Y({label}_n), .A(_13980_), .B_N({old}));\nendmodule")
    dest.write_text(data)


def calibrate(work, gates, regs, meta, cases):
    """Synthetic delays test the judge on reachable transitions, without routing claims."""
    links, arcs = {}, {}
    for name, (_, inst, _, _) in gates.items():
        links[inst+".CLK"] = "clk", (400, 400)
        links[name] = inst+".Q", (160, 160)
        delay = 780 if name.startswith("uio_oe") else 450
        arcs[inst] = [("CLK", "", (delay, delay))]
    check(len(gates) == 14, "expected direct outputs before placement")
    (work/"launch.txt").write_text("".join(c["before"]+" "+c["after"]+"\n" for c in cases))
    results = []
    for extra in (0, 400):
        arcs[meta["launch"]["uio_out[0]"]] = [("CLK", "", (450+extra, 450+extra))]
        src = wave.source(gates, regs, links, arcs, cases)
        metrics = wave.analyze(cases, release.simulate(work, src, cases))
        results.append(dict(extra_data_ps=extra, **metrics))
    return results


def inputs():
    paths = [Path(__file__).resolve(), Path(reset.__file__).resolve(), Path(wave.__file__).resolve(),
             Path(reset.connectivity.__file__).resolve(), ROOT/"physical/startup.py", ROOT/"v2/io_regression.py"]
    return {**release.sources(), **{str(p.relative_to(ROOT)): digest(p) for p in paths}}


def validate(data):
    check(data["sources"] == inputs() and data["level"] == "floorplan with synthetic delay controls"
          and data["models"] == oe.read(ROOT/"evidence/gate-matrix.json")["cell_models"],
          "wrong preflight dependencies")
    check(data["coverage"] == wave.coverage(*wave.vectors()), "missing peer cases")
    conn = data["connectivity"]
    check(conn["original_sha256"] == FLOORPLAN and conn["guards"] == {k: reset.GUARD for k in GUARDS}
          and not conn["added"] and (conn["nets"], conn["terminals"]) == (36434, 110468),
          "guard preflight changed functional wiring")
    ref = oe.read(ROOT/"evidence/registered-oe.json")
    for key, wanted in (("original", "000x000x"), ("repaired", "00000000")):
        p, c = data[key]["proof"], data[key]["cold"]
        check(p["netlist_sha256"] == c["netlist_sha256"] == conn[key+"_sha256"] and
              p["library_sha256"] == ref["library_sha256"] and
              p["guards"] == (GUARDS if key == "repaired" else {}) and
              p["reset_and_disable"] and p["guard_equivalence"] and p["stuck_enable_rejected"] and
              p["cuts"] == {"Q": 3089, "A_DOUT": 96} and p["free_inputs"] == 1530, "reset proof")
        check(len(c["rows"]) == 9 and len({(r["ctl"], r["ui"], r["pad"]) for r in c["rows"]}) == 9
              and c["unknown_first"] == (9 if key == "original" else 0) and
              all(r["first"] == wanted and r["second"] == "00000000" for r in c["rows"]),
              "lost first-edge reset control")
    check([(r["extra_data_ps"], r["simultaneous"], r["minimum_gap_ps"], r["nonpositive"])
           for r in data["synthetic"]] == [(0, 168, 330, 0), (400, 168, -70, 24)], "skew control")


def run(net, work):
    work.mkdir(parents=True, exist_ok=True)
    guarded = work/"trial.v"
    trial(net, guarded)
    record = dict(level="floorplan with synthetic delay controls", sources=inputs(),
                  models={p.name: digest(p) for p in release.CELLS})
    for key, path in (("original", net), ("repaired", guarded)):
        record[key] = dict(proof=reset.prove(path, work/key), cold=reset.cold(path, work/key))
    record["connectivity"] = reset.compare(net, guarded, record["repaired"]["proof"])
    gates, regs, meta = wave.structure(guarded)
    stream, cases, queries = wave.vectors()
    record["coverage"] = wave.coverage(stream, cases, queries)
    record["capture_sha256"] = wave.capture(guarded, work, gates, regs, stream, cases, queries)
    record["synthetic"] = calibrate(work, gates, regs, meta, cases)
    validate(record)
    oe.save(work/"preflight.json", record)


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("net", type=Path)
    ap.add_argument("work", type=Path)
    args = ap.parse_args()
    run(args.net.resolve(), args.work.resolve())
