"""Exercise registered pins at the routed boundary, including within a clock.

The complete netlist determines the reachable launch values. Only the
post-register cells and their clock tree are replayed with extracted delays.
Each path must consist solely of non-inverting cells and a single register.
"""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re
import subprocess

from experiments import registered_oe as oe
from physical import pin_windows as pw, release, startup
from v2 import io_regression as regression
from v2.bench import Wire
from v2.builder import Frame, example
from v2.physical import ROOT, once, digest

check = oe.require
OUTPUTS = release.OUTPUTS
TRIALS = list(product(pw.CORNERS, release.SAMPLES))


def structure(net):
    """Check every driver from each output back through the clock and reset."""
    drivers = {}
    for model, inst, body in re.findall(r"sg13cmos5l_(\w+)\s+(\w+)\s*\(([^;]*)\);", net.read_text()):
        pins = {p: n.strip().lstrip("\\").replace(" ", "")
                for p, n in re.findall(r"\.(\w+)\(([^)]*)\)", body)}
        for port in ("Q", "X", "Y", "L_HI"):
            if pins.get(port):
                drivers.setdefault(pins[port], []).append((model, inst, port, pins))
    gates, launch, paths = {}, {}, {}
    for name in OUTPUTS:
        node, path, clock = name, [], False
        while node != "clk":
            check(node not in path and len(drivers.get(node, [])) == 1, "ambiguous driver " + node)
            path.append(node)
            model, inst, out, pins = drivers[node][0]
            if out == "Q":
                check(not clock and model == "dfrbpq_1" and set(pins) == {"CLK", "D", "Q", "RESET_B"},
                      "unexpected launch register " + inst)
                reset = drivers.get(pins["RESET_B"], [])
                check(len(reset) == 1 and reset[0][0] == "tiehi" and reset[0][2] == "L_HI",
                      "non-static register reset " + inst)
                clock = True
                launch[name] = inst
                paths[name] = [gates[n][0] for n in path[:-1]]
                pin = "CLK"
            else:
                check(out == "X" and set(pins) == {"A", "X"} and
                      re.fullmatch(r"buf_(?:1|2|4|8|16)|dlygate4sd3_1", model),
                      f"{name} has unexpected {model} driver {inst}")
                pin = "A"
            gates[node] = model, inst, out, {pin: pins[pin]}
            node = pins[pin]
        check(clock, "no launch register for " + name)
    check(len(set(launch.values())) == len(OUTPUTS), "shared output register")
    check(len({g[1] for g in gates.values()}) == len(gates), "duplicate instance names")
    # Capture in bus order, high bit first on each bus.
    regs = [next(key for key, gate in gates.items() if gate[1] == launch[name])
            for name in OUTPUTS[6::-1] + OUTPUTS[13:6:-1]]
    return gates, regs, dict(launch=launch, paths=paths, cells=len(gates))


def traffic():
    """Exercise both directions of data changes at turn-on, plus open-drain release."""
    for pin, firmware, filtered, little, drain in product(range(7), *[(False, True)]*4):
        frame = Frame(pins=tuple((pin+k) % 7 for k in (4, 5, 6, 0)),
                      lsb=little, glitch_filter=filtered, open_drain=drain,
                      select_high=bool(pin & 1), falling=bool(pin & 2))
        p = example("mixed" if firmware else "echo", frame=frame)
        w = Wire(p)
        for phase, x in enumerate((0x82, 0x81, 0x82)):
            value = (73 * (x & 15) + 41) & 255
            w.send(x if firmware else value, value, p.earliest_capture, phase,
                   period=12 if filtered else 8)
        yield w


def vectors():
    stream, cases, queries = bytearray(), [], []
    for kind, generator in (("startup", startup), ("release", release)):
        part, trials = generator.vectors()
        for case in trials:
            edge = len(stream)//3 + case["edge"]
            cases.append(dict(kind=kind, pin=case["pin"], edge=edge, bit=case["bit"]))
            if kind == "startup" and case["mode"] == "start":
                queries.append(edge + 13)
        stream.extend(part)
    batch = list(traffic())
    for wire, (pins, status) in zip(batch, regression.transactions(batch)):
        wire.judge(pins, status)
        pin = wire.f.pins[-1]
        offset = len(stream)//3
        for tr in wire.transactions:
            queries.append(offset + tr.end)
            for t in range(tr.start, tr.end):
                (a, x), (b, y) = pins[t:t+2]
                if x == y and not (x & (a ^ b)):
                    continue
                check((x | y) == 1 << pin, "unexpected second driver")
                kind = "turn_on" if not x else "turn_off" if not y else "shift"
                cases.append(dict(kind=kind, pin=pin, edge=offset + t, bit=(b >> pin) & 1))
        stream.extend(wire.stream)
    check(all(stream[3*t] == 0x77 and not stream[3*t+1] & 128 for t in queries), "bad status probe")
    return stream, cases, queries


def coverage(stream, cases, queries):
    counts = Counter(r["kind"] for r in cases)
    for kind in ("turn_on", "turn_off", "shift"):
        check({r["pin"] for r in cases if r["kind"] == kind} == set(range(7)), "missing " + kind)
    check(counts["startup"] == counts["release"] == 112 and counts["turn_on"] == counts["turn_off"]
          and len(queries) == 392, "incomplete pin exercise")
    return dict(clocks=len(stream)//3, counts=dict(counts), transitions=len(cases),
                probes=len(queries), stimulus_sha256=sha256(stream).hexdigest(),
                cases_sha256=sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest())


def capture(net, work, gates, regs, stream, cases, queries):
    """Sample actual Q values along with the external ports. Never force a flop."""
    state = ",".join("dut." + gates[n][1] + ".Q" for n in regs)
    tb = (ROOT / "tests/gatecheck.sv").read_text()
    tb = once(tb, r'"%b %b %b\n",data & enable,enable,host',
              r'"%b %b %b %b\n",{' + state + '},data,enable,host')
    (work / "launch.sv").write_text(tb)
    (work / "input").write_text("".join(f"{a:02x}{b:02x}{c:02x}\n"
        for c, b, a in zip(stream[::3], stream[1::3], stream[2::3])))
    subprocess.run(["iverilog", "-g2012", "-s", "gatecheck", "-o", "capture", "launch.sv",
                    *release.CELLS, release.RAM, net], cwd=work, check=True, timeout=180)
    subprocess.run(["vvp", "capture"], cwd=work, check=True, timeout=360)
    lines = (work / "out").read_text().splitlines()
    check(len(lines)*3 == len(stream), "truncated routed capture")
    actual = regression.observe(stream)
    for t, line in enumerate(lines[1:], 1):
        state, data, en, host = line.split()
        check(re.fullmatch("[01]{8}", en), f"unknown gate enable at clock {t}: {en}")
        mask = int(en, 2)
        check(mask == actual[3*t+1] and (not mask or not ((int(data, 2) ^ actual[3*t]) & mask)),
              f"pin mismatch at {t}")
    for t in queries:
        check(int(lines[t].split()[3], 2) == actual[t*3+2] == 3, f"unready on probe {t}")
    for c in cases:
        for k, side in enumerate(("before", "after")):
            t = c["edge"] + k
            state, data, en, _ = lines[t].split()
            check(re.fullmatch("[01]{14}", state) and int(state, 2) == int(data, 2)*128 + int(en, 2),
                  "unknown Q or Q differs from pad source")
            c[side] = state
            c[side+"_pins"] = int(data, 2), int(en, 2)
        a, x = c["before_pins"]
        b, y = c["after_pins"]
        m = 1 << c["pin"]
        kind = c["kind"]
        if kind == "startup":
            check(x == y == 0, "drive during idle handoff")
        elif kind in ("release", "turn_off"):
            check(x == m and y == 0 and not (m & (a ^ b)), "unstable release")
        elif kind == "turn_on":
            check(x == 0 and y == m, "missing enable")
        else:
            check(x == y == m and (a ^ b) == m, "missing shift")
        if kind != "startup":
            check(b & m == c["bit"]*m, "wrong data level")
    return digest(work / "out")

def source(gates, regs, links, arcs, cases):
    """Use the shared specify-path generator with a 14-bit file-driven launch task."""
    template = release.generate(gates, regs, links, arcs, [])
    check(len(regs) == 14 and len(cases) > 0, "invalid transition count")
    loop = """integer handle, k;
reg [13:0] first, second;
initial begin
  handle = $fopen("launch.txt", "r");
  if (handle == 0) $fatal(1, "missing launches");
  for (k=0; k<COUNT; k=k+1) begin
    if ($fscanf(handle, "%b %b", first, second) != 2) $fatal(1, "bad launch");
    q = first; #10416; clk = 1; #10417; clk = 0; #10416;
    if ({data,oe} !== first) $fatal(1, "bad initial endpoint %d", k);
    q = second; trial = k; epoch = $time; clk = 1;
    #10417; clk = 0; #10416; trial = -1;
    if ({data,oe} !== second) $fatal(1, "bad final endpoint %d", k);
  end
  $fclose(handle);
"""
    return once(template, 'initial begin\n $display("DONE");',
                loop.replace("COUNT", str(len(cases))) + ' $display("DONE");')


def analyze(cases, traces):
    """Require monotone transitions and report every reachable early turn-on."""
    check(len(cases) == len(traces) and cases, "partial event set")
    gaps, releases, arrivals = [], [], []
    for i, (case, trace) in enumerate(zip(cases, traces)):
        a, x = case["before_pins"]
        b, y = case["after_pins"]
        mask, kind = 1 << case["pin"], case["kind"]
        t0, changed, gated = -1, None, None
        for t, d, en in trace:
            check(0 < t < 20833 and t > t0, "untimed or duplicate event")
            check((en, d) != (x, a) and not ((x ^ en) & ~(x ^ y)), "unexpected enable pulse")
            check(not ((a ^ d) & ~(a ^ b)), "unexpected data pulse")
            if (a ^ d) & mask:
                changed = t
            if (x ^ en) & mask:
                gated = t
            a, x, t0 = d, en, t
            arrivals.append(t)
        check((a, x) == (b, y), "incomplete simulated handoff")
        if kind == "turn_on":
            check(gated is not None, "missing turn-on")
            if changed is not None:
                gaps.append((gated-changed, i))
        elif kind in ("turn_off", "release"):
            check(gated is not None and changed is None, "data moved on release")
            releases.append(gated)
        elif kind == "startup":
            check(gated is None and y == 0, "START/STOP glitch")
        elif kind == "shift":
            check(changed is not None and gated is None, "missing active shift")
        else:
            raise ValueError("unknown launch class")
    check(gaps and releases and arrivals, "missing enable or release controls")
    return dict(simultaneous=len(gaps), minimum_gap_ps=min(gaps)[0],
                worst_transition=min(gaps)[1], nonpositive=sum(g <= 0 for g, _ in gaps),
                releases=len(releases), first_disable_ps=min(releases), last_disable_ps=max(releases),
                last_change_ps=max(arrivals), events=len(arrivals))


def run(final, work):
    work.mkdir(parents=True, exist_ok=True)
    net = final / "nl/tt_um_lanes.nl.v"
    gates, regs, report = structure(net)
    stream, cases, queries = vectors()
    report["coverage"] = coverage(stream, cases, queries)
    report["capture_sha256"] = capture(net, work, gates, regs, stream, cases, queries)
    report["netlist_sha256"] = digest(net)
    report["models"] = {p.name: digest(p) for p in release.CELLS}
    oe.save(work/"cases.json", cases)
    launch = "".join(c["before"]+" "+c["after"]+"\n" for c in cases)
    report["launch_sha256"] = sha256(launch.encode()).hexdigest()
    report["rows"] = []
    for corner, column in TRIALS:
        sdf, = (final / "sdf" / ("nom_" + corner)).glob("*.sdf")
        folder = work / f"{corner}_{column}"
        folder.mkdir(exist_ok=True)
        (folder/"launch.txt").write_text(launch)
        links, arcs = release.timing(sdf, gates, column)
        text = source(gates, regs, links, arcs, cases)
        traces = release.simulate(folder, text, cases)
        row = dict(corner=corner, column=column, sdf_sha256=digest(sdf), links=len(links),
                   trace_sha256=digest(folder/"events.log"), source_sha256=digest(folder/"cone.sv"),
                   **analyze(cases, traces))
        report["rows"].append(row)
        print(corner, column, row["minimum_gap_ps"], row["nonpositive"], flush=True)
    oe.save(work/"waveforms.json", report)
    return report


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("final", type=Path)
    ap.add_argument("work", type=Path)
    args = ap.parse_args()
    measurement = run(args.final.resolve(), args.work.resolve())
    check(all(r["nonpositive"] == 0 for r in measurement["rows"]), "early output enables")
