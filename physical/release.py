"""Check for pulses while a reply is being released, between sample edges.

Capture the launch state on the full chip, then replay the extracted output
cones with cell and wire delays. This is a digital sensitivity test. It does
not predict analog pulse filtering, metastability or external pad voltage.
"""
from argparse import ArgumentParser
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re
import subprocess

from physical import pin_windows as pw
from v2.bench import Wire
from v2.builder import Frame, example
from v2.sim import ROOT, RAM

MODEL = ROOT / ".tools"
CELLS = [MODEL / ("sg13cmos5l_" + name + ".v") for name in ("udp", "stdcell")]
OUTPUTS = [f"uio_{bus}[{i}]" for bus in ("out", "oe") for i in range(7)]
MODES = ("stop", "reset", "disable", "deselect")
SAMPLES = ("min", "typ", "max")


def check(condition, why):
    if not condition:
        raise ValueError(why)


def vectors():
    """Stop a real image with the first high or low reply already driven."""
    stream = bytearray()
    cases = []
    for pin, bit, lsb, mode in product(range(7), range(2), (False, True), MODES):
        pins = tuple((pin + d) % 7 for d in (4, 5, 6, 0))
        wire = Wire(example("echo", frame=Frame(pins=pins, lsb=lsb)))
        value = 255 * bit
        wire.send(value, value, gap=12, period=24)
        # No shifted bit yet. The host sees the reply before stopping.
        cut = wire.transactions[0].start + 5
        del wire.stream[3 * cut:]
        pads = wire.state(1, bit)
        if mode == "deselect":
            wire.tick(n=2)  # propagates through the two input registers
            wire.tick()
        else:
            wire.tick(pads, ui=1 if mode == "stop" else 0,
                      ctl={"stop": 3, "reset": 2, "disable": 1}[mode])
        cases.append(dict(pin=pin, bit=bit, lsb=lsb, mode=mode, edge=len(stream)//3 + wire.t - 1))
        wire.tick(n=4, ui=0)
        stream.extend(wire.stream)
    return stream, cases


def cone(net):
    drivers = {}
    for model, inst, body in re.findall(r"sg13cmos5l_(\w+)\s+(\w+)\s*\(([^;]*)\);", net.read_text()):
        ports = {p: n.strip().lstrip("\\").replace(" ", "")
                 for p, n in re.findall(r"\.(\w+)\(([^)]*)\)", body)}
        for p in ("Q", "Y", "X"):
            if p in ports:
                drivers[ports[p]] = (model, inst, p, ports)
    gates = {}
    def visit(name):
        if name == "clk" or name in gates:
            return
        model, inst, out, ports = drivers[name]
        if out == "Q":
            check(model == "dfrbpq_1", "unexpected launch register")
            ins = {"CLK": ports["CLK"]}
        else:
            ins = {p: n for p, n in ports.items() if p != out}
        gates[name] = (model, inst, out, ins)
        for n in ins.values():
            visit(n)
    for name in OUTPUTS:
        visit(name)
    regs = sorted(n for n, (_, _, p, _) in gates.items() if p == "Q")
    check(len(regs) == 24, "wrong output cone")
    return gates, regs


def capture(net, work, gates, regs, stream, cases):
    """Read all launch registers at the two stable endpoints. No state forcing."""
    state = ",".join("dut." + gates[n][1] + ".Q" for n in regs)
    tb = (ROOT / "tests/gatecheck.sv").read_text()
    old = '$fwrite(sink,"%b %b %b\\n",data & enable,enable,host);'
    check(tb.count(old) == 1, "capture point changed")
    tb = tb.replace(old, '$fwrite(sink,"%b %b %b\\n",{' + state + '},data,enable);')
    (work / "launch.sv").write_text(tb)
    (work / "input").write_text("".join(f"{a:02x}{b:02x}{c:02x}\n"
        for c, b, a in zip(stream[::3], stream[1::3], stream[2::3])))
    subprocess.run(["iverilog", "-g2012", "-s", "gatecheck", "-o", "capture", "launch.sv",
                    *CELLS, RAM, net], cwd=work, check=True)
    subprocess.run(["vvp", "capture"], cwd=work, check=True)
    lines = (work / "out").read_text().splitlines()
    check(len(lines) * 3 == len(stream), "truncated gate capture")
    for case in cases:
        t, pin, bit = case["edge"], case["pin"], case["bit"]
        before, after = [line.split() for line in lines[t:t+2]]
        check(int(before[2], 2) == 1 << pin and int(after[2], 2) == 0,
              f"not a release {case} {before} {after}")
        check(all((int(s[1], 2) >> pin) & 1 == bit for s in (before, after)), "sampled data change")
        for field, s in (("before", before), ("after", after)):
            check(re.fullmatch("[01]{24}", s[0]), "unknown state")
            case[field] = s[0]
            case[field + "_pins"] = [int(s[k], 2) for k in (1, 2)]


def timing(path, gates, column):
    """Decode only scalar, combinational and CLK-to-Q arcs in the output cones."""
    text = path.read_text()
    check('(DESIGN "tt_um_lanes")' in text and "(TIMESCALE 1ns)" in text, "wrong SDF units")
    index = SAMPLES.index(column)
    def delay(pair):
        triplets = re.findall(r"\(([\d.:]+)\)", pair)
        check(len(triplets) in (1, 2), "missing SDF delay")
        ps = [round(1000 * float(t.split(":")[index])) for t in triplets]
        return ps[0], ps[-1]
    links = {}
    wanted = {inst + "." + p for _, inst, _, ins in gates.values() for p in ins} | set(OUTPUTS)
    for src, dst, values in re.findall(r"\(INTERCONNECT (\S+) (\S+) (.*)", text):
        if dst in wanted:
            check(dst not in links, "duplicate wire")
            links[dst] = src, delay(values)
    check(set(links) == wanted, "missing wires")
    cells = {inst: (kind, out, ins) for kind, inst, out, ins in gates.values()}
    arcs = {}
    for block in text.split("\n (CELL\n")[1:]:
        tag = re.search(r"\(INSTANCE (\w+)\)", block)
        if not tag or tag[1] not in cells:
            continue
        inst = tag[1]
        model, output, inputs = cells[inst]
        check(f'(CELLTYPE "sg13cmos5l_{model}")' in block and inst not in arcs, "wrong SDF cell")
        entries = []
        condition = ""
        for line in block.splitlines():
            line = line.strip()
            if line.startswith("(COND "):
                condition = line[6:]
                check(bool(re.fullmatch(r"[A-Z0-9_() '&=!|b]+", condition)), "unparsed SDF condition")
            elif line.startswith("(IOPATH "):
                _, pin, to, pair = line.split(maxsplit=3)
                if pin in inputs and to == output:
                    entries.append((pin, condition, delay(pair)))
                condition = ""
        check(sorted(p for p, cond, _ in entries if not cond) == sorted(inputs), "missing IOPATH " + inst)
        arcs[inst] = entries
    check(set(cells) == set(arcs), "incomplete SDF cell coverage")
    return links, arcs


def generate(gates, regs, links, arcs, cases):
    """Emit explicit interconnect delays plus per-instance specify paths.

    The library provides combinational truth functions. Launch flops are cut
    at D and replay the actual captured Q values on the routed clock tree.
    """
    modules = ["\x60timescale 1ps/1ps"]
    top = ["module replay;", "reg clk = 0;", f"reg [{len(regs)-1}:0] q;",
           "wire [6:0] data, oe;", "integer trial = -1;", "time epoch;"]
    nets = {name: f"n{i}" for i, name in enumerate(gates)}
    nets["clk"] = "clk"
    top.append("wire " + ", ".join(nets[n] for n in gates) + ";")

    def connection(driver, dst):
        src, (rise, fall) = links[dst]
        expected = "clk" if driver == "clk" else ".".join(gates[driver][1:3])
        check(src == expected, "wire/netlist mismatch " + dst)
        return f"assign #({rise},{fall}) {{}} = {nets[driver]};"

    for i, (net, (model, inst, out, ins)) in enumerate(gates.items()):
        inputs = []
        for port, driver in ins.items():
            node = f"w{i}_{port}"
            top.extend([f"wire {node};", connection(driver, inst + "." + port).format(node)])
            inputs.append(f".{port}({node})")
        if out == "Q":
            (pin, cond, (rise, fall)), = arcs[inst]
            check(pin == "CLK" and not cond, "unknown clock arc")
            top.extend([f"reg f{i};",
                        f"always @(posedge w{i}_CLK) f{i} <= q[{len(regs)-1-regs.index(net)}];",
                        f"assign #({rise},{fall}) {nets[net]} = f{i};"])
            continue
        # Wrap each functional model so each routed instance has its own delays.
        args = ", ".join([*ins, out])
        modules += [f"module cell{i}({args});", "input " + ", ".join(ins) + ";",
                    f"output {out}; wire val;",
                    f"sg13cmos5l_{model} u(" + ", ".join([f".{p}({p})" for p in ins] +
                                                         [f".{out}(val)"]) + ");",
                    f"buf ({out}, val);", "specify"]
        for port, condition, (rise, fall) in arcs[inst]:
            alternatives = any(p == port and expr for p, expr, _ in arcs[inst])
            prefix = f"if ({condition}) " if condition else "ifnone " if alternatives else ""
            modules.append(f"{prefix}({port} => {out}) = ({rise}, {fall});")
        modules.extend(["endspecify", "endmodule"])
        top.append(f"cell{i} gate{i}(" + ", ".join(inputs + [f".{out}({nets[net]})"]) + ");")
    for name in OUTPUTS:
        top.append(connection(name, name).format(name.replace("uio_out", "data").replace("uio_oe", "oe")))
    top += ['always @(data or oe) if (trial >= 0) $display("E %0d %0d %b %b",trial,$time-epoch,data,oe);',
            "initial begin"]
    for i, case in enumerate(cases):
        top += [f"q = 24'b{case['before']}; #10416; clk = 1; #10417; clk = 0; #10416;",
                f"if (data !== 7'd{case['before_pins'][0]} || oe !== 7'd{case['before_pins'][1]}) "
                f'$fatal(1, "bad initial state {i}");',
                f"q = 24'b{case['after']}; trial = {i}; epoch = $time; clk = 1;",
                "#10417; clk = 0; #10416; trial = -1;",
                f"if (data !== 7'd{case['after_pins'][0]} || oe !== 7'd0) "
                f'$fatal(1, "bad final state {i}");']
    top += [' $display("DONE");', "end", "endmodule"]
    return "\n".join(modules + top) + "\n"


def simulate(work, source, cases):
    (work / "cone.sv").write_text(source)
    cmd = ["iverilog", "-g2012", "-gspecify", "-s", "replay", "-o", "replay", *CELLS, "cone.sv"]
    with (work / "compile.log").open("w") as log:
        subprocess.run(cmd, cwd=work, stdout=log, stderr=subprocess.STDOUT, check=True)
    check("error" not in (work / "compile.log").read_text().lower(), "compile error")
    trace = subprocess.run(["vvp", "replay"], text=True, cwd=work, stdout=subprocess.PIPE)
    (work / "events.log").write_text(trace.stdout)
    lines = trace.stdout.splitlines()
    check(trace.returncode == 0 and lines[-1] == "DONE", "bad timing replay " + trace.stdout[-150:])
    events = [[] for _ in cases]
    for line in lines[:-1]:
        tag, i, t, data, oe = line.split()
        check(tag == "E" and 0 <= int(i) < len(cases), "unexpected event")
        events[int(i)].append((int(t), int(data, 2), int(oe, 2)))
    return events


def summarize(cases, events):
    check(len(cases) == len(events), "missing simulated releases")
    hazards = []
    off = []
    for i, (case, trace) in enumerate(zip(cases, events)):
        mask = 1 << case["pin"]
        before = case["bit"] * mask
        check(trace and trace[-1][1:] == (before, 0), "missing output disable")
        # The clock tree, CLK->Q, logic and long OE chain must actually be timed.
        check(1000 < trace[-1][0] < 20833 and
              all(0 < a[0] < b[0] for a, b in zip(trace, trace[1:])), "bad event timing")
        check(all(oe == mask for _, _, oe in trace[:-1]), "unexpected enable transition")
        off.append(trace[-1][0])
        if len(trace) == 1:
            continue
        check(len(trace) == 3 and trace[0][1] == before ^ mask and trace[1][1] == before,
              "unexpected data transition")
        hazards.append([i, trace[0][0], trace[1][0]])
    return dict(disable_ps=off, pulses=hazards)


def statistics(rows, cases):
    pulses = [(i, start, end) for row in rows for i, start, end in row["pulses"]]
    return dict(cases=len(cases), simulations=len(rows) * len(cases), failed=len(pulses),
                affected_pins=sorted({cases[i]["pin"] for i, _, _ in pulses}),
                affected_modes=sorted({cases[i]["mode"] for i, _, _ in pulses}),
                peak_width_ps=max((end-start for _, start, end in pulses), default=0))


def sources():
    return {str(p.relative_to(ROOT)): pw.digest(p) for p in
            (Path(__file__).resolve(), Path(pw.__file__).resolve(), ROOT / "tests/gatecheck.sv",
             ROOT / "v2/bench.py", ROOT / "v2/builder.py", RAM)}


def validate(report):
    ref = json.loads((ROOT / "evidence/route.json").read_text())["repaired"]
    models = json.loads((ROOT / "evidence/gate-matrix.json").read_text())["cell_models"]
    check(report["sources"] == sources() and report["models"] == models, "stale release inputs")
    stream, cases = vectors()
    check(report["netlist_sha256"] == ref["hashes"]["nl"]
          and report["stimulus_sha256"] == sha256(stream).hexdigest(), "wrong release experiment")
    check(report["registers"] == 24 and report["cells"] == 277 and report["links"] == 359
          and report["sampled_checks"] == 112, "partial timing cone")
    rows = report["rows"]
    check([(r["corner"], r["column"]) for r in rows] == list(product(pw.CORNERS, SAMPLES)),
          "missing delay selection")
    for c in pw.CORNERS:
        check(len({r["sdf_sha256"] for r in rows if r["corner"] == c}) == 1, "inconsistent SDF")
    for r in rows:
        off = r["disable_ps"]
        check(len(off) == len(cases) and all(1000 < t < 20833 for t in off), "bad disable time")
        check(all(re.fullmatch(r"[a-f0-9]{64}", r[k]) for k in ("sdf_sha256", "source_sha256", "trace_sha256")),
              "missing replay digest")
        ids = []
        for i, start, end in r["pulses"]:
            check(0 <= i < len(cases) and 0 < start < end < off[i], "pulse outside drive interval")
            check(cases[i]["bit"] and cases[i]["mode"] != "deselect", "low or normal release failed")
            ids.append(i)
        check(sorted(set(ids)) == ids, "duplicate pulse")
    check(report["summary"] == statistics(rows, cases) and report["summary"]["failed"] > 0
          and report["summary"]["affected_modes"] == sorted(MODES[:3]), "lost release counterexample")


def run(final, work):
    net = final / "nl/tt_um_lanes.nl.v"
    gates, regs = cone(net)
    stream, cases = vectors()
    work.mkdir(exist_ok=True, parents=True)
    capture(net, work, gates, regs, stream, cases)
    (work / "launch.json").write_text(json.dumps(cases, indent=2) + "\n")
    rows = []
    for c, column in product(pw.CORNERS, SAMPLES):
        sdf, = (final / "sdf" / ("nom_" + c)).glob("*.sdf")
        links, arcs = timing(sdf, gates, column)
        folder = work / (c + "_" + column)
        folder.mkdir(exist_ok=True)
        source = generate(gates, regs, links, arcs, cases)
        trace = simulate(folder, source, cases)
        rows.append(dict(corner=c, column=column, sdf_sha256=pw.digest(sdf),
                         source_sha256=pw.digest(folder / "cone.sv"),
                         trace_sha256=pw.digest(folder / "events.log"), **summarize(cases, trace)))
    report = dict(sources=sources(), models={p.name: pw.digest(p) for p in CELLS},
                  netlist_sha256=pw.digest(net), stimulus_sha256=sha256(stream).hexdigest(),
                  registers=len(regs), cells=len(gates), links=len(links), sampled_checks=len(cases),
                  rows=rows, summary=statistics(rows, cases))
    validate(report)
    return report


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("final", type=Path, help="repaired runs/wokwi/final directory")
    ap.add_argument("--work", type=Path, default=ROOT / "build/release")
    args = ap.parse_args()
    report = run(args.final.resolve(), args.work.resolve())
    (args.work / "release.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report["summary"])
