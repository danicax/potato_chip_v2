"""Replay START and STOP on a selected reply pin with and without a conflicting preload."""
from argparse import ArgumentParser
from dataclasses import replace
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re

from physical import pin_windows as pw, release
from physical.release import check
from v2.bench import Wire
from v2.builder import Frame, example
from v2.sim import ROOT


def vectors():
    stream, cases = bytearray(), []
    for pin, bit, drain, preload in product(range(7), range(2), (False, True), (False, True)):
        pins = tuple((pin + n) % 7 for n in (4, 5, 6, 0))
        program = example("echo", frame=Frame(pins=pins, open_drain=drain))
        image = bytearray(program.image)
        image[3] = bit << pin
        image[4] = int(preload) << pin
        w = Wire(replace(program, image=bytes(image)))
        for mode, edge in (("start", w.boot - 1), ("stop", w.t)):
            cases.append(dict(pin=pin, bit=bit, drain=drain, preload=preload,
                              mode=mode, edge=len(stream)//3 + edge))
        w.tick(ui=1)
        w.tick(n=4)
        stream.extend(w.stream)
    return stream, cases


def launches(net, work, stream, cases, gates, regs):
    # Reuse the complete chip capture, then apply the high-Z endpoint
    # contract here. The earlier release test starts from a *driven* pin.
    release.capture(net, work, gates, regs, stream, [])
    lines = (work / "out").read_text().splitlines()
    for case in cases:
        edge, pin = case["edge"], case["pin"]
        for k, name in enumerate(("before", "after")):
            state, data, oe = lines[edge+k].split()
            check(re.fullmatch("[01]{24}", state) and int(oe, 2) == 0, "invalid start/stop state")
            values = dict(zip(regs, map(int, state)))
            check(values["run"] == (k if case["mode"] == "start" else 1-k), "image did not run")
            if case["mode"] == "start":
                check(values[f"enable[{pin}]"] == case["preload"], "wrong firmware request")
            case[name], case[name + "_pins"] = state, [int(data, 2), 0]


def pulses(cases, events):
    check(len(events) == len(cases), "partial waveform collection")
    out = []
    for i, (case, row) in enumerate(zip(cases, events)):
        mask = 1 << case["pin"]
        last, on = -1, None
        for t, data, oe in row:
            check(last < t < 20833 and oe in (0, mask), "bad time or unintended second driver")
            if oe and on is None:
                on = t
            if not oe and on is not None:
                out.append([i, on, t])
                on = None
            last = t
        check(on is None, "driver remains active")
    return out


def summary(rows, cases):
    hits = [(i, end-start) for r in rows for i, start, end in r["pulses"]]
    return dict(cases=len(cases), replays=len(cases)*len(rows), pulses=len(hits),
                affected_cases=sum(len(set(i for i, _, _ in r["pulses"])) for r in rows),
                peak_ps=max((width for i, width in hits), default=0),
                pins=sorted({cases[i]["pin"] for i, _ in hits}),
                modes=sorted({cases[i]["mode"] for i, _ in hits}),
                unmasked=sum(not cases[i]["preload"] for i, _ in hits))


def validate(result):
    def read(name):
        return json.loads((ROOT / "evidence" / (name + ".json")).read_text())
    ref = read("release")
    stream, cases = vectors()
    check(result["checker"] == pw.digest(Path(__file__)) and result["inputs"] == release.sources()
          and result["models"] == ref["models"] and result["netlist_sha256"] == ref["netlist_sha256"]
          and result["stimulus_sha256"] == sha256(stream).hexdigest(), "different startup inputs")
    rows = result["rows"]
    check([(r["corner"], r["column"], r["sdf_sha256"]) for r in rows] ==
          [(r["corner"], r["column"], r["sdf_sha256"]) for r in ref["rows"]], "mixed delays")
    for row in rows:
        last_end = {}
        for i, start, end in row["pulses"]:
            check(0 <= i < len(cases) and last_end.get(i, 0) < start < end < 20833, "bad pulse")
            last_end[i] = end
        check(re.fullmatch("[a-f0-9]{64}", row["trace_sha256"]), "missing trace")
    s = summary(rows, cases)
    check(s == result["summary"] and s["pulses"] > 0 and not s["unmasked"], "lost preload control")


def run(final, work):
    work.mkdir(exist_ok=True, parents=True)
    net = final / "nl/tt_um_lanes.nl.v"
    gates, regs = release.cone(net)
    stream, cases = vectors()
    launches(net, work, stream, cases, gates, regs)
    rows = []
    for corner, column in product(pw.CORNERS, release.SAMPLES):
        sdf, = (final / "sdf" / ("nom_" + corner)).glob("*.sdf")
        folder = work / (corner + "_" + column)
        folder.mkdir(exist_ok=True)
        links, arcs = release.timing(sdf, gates, column)
        events = release.simulate(folder, release.generate(gates, regs, links, arcs, cases), cases)
        rows.append(dict(corner=corner, column=column, sdf_sha256=pw.digest(sdf),
                         trace_sha256=pw.digest(folder / "events.log"), pulses=pulses(cases, events)))
    result = dict(checker=pw.digest(Path(__file__)), inputs=release.sources(), netlist_sha256=pw.digest(net),
                  models={p.name: pw.digest(p) for p in release.CELLS},
                  stimulus_sha256=sha256(stream).hexdigest(), rows=rows, summary=summary(rows, cases))
    validate(result)
    (work / "startup.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result["summary"])


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("final", type=Path)
    ap.add_argument("--work", type=Path, default=ROOT / "build/startup")
    args = ap.parse_args()
    run(args.final.resolve(), args.work.resolve())
