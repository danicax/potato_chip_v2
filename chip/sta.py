"""Map a design to the foundry's cells and estimate its slowest paths, without a layout: python3 chip/sta.py [--groups 3] [--lanes 4] [--s7 PROJECT.SV]

This is an estimate for comparing designs, not signoff. It uses the typical cell library, a fixed wire load per connection, and one factor from typical to the slow
corner, taken from the memory's two libraries. Gates on slow paths are then made stronger and busy wires split with buffers, as layout tools do. Without that step two
versions of one design differed by 2 ns for no reason. Clock tree, long wires, crosstalk and hold are not modelled. Compare a design with S7, which meets 60 MHz.
"""

import argparse
from bisect import bisect_right
from collections import defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".tools/oss-cad-suite/bin"
LIB = ROOT / ".tools/sg13cmos5l_typ.lib"
MACRO = "RM_IHPSG13_1P_256x32_c2_bm_bist"
MACRO_AREA = 416.64 * 118.78                   # from the foundry's LEF, as measured for S6 and S7
SLOW = 5.50 / 3.07                             # the memory's read time, slow against typical, from its own two libraries
WIRE = 0.006                                   # pF for every input a wire reaches
PERIOD, UNCERTAINTY, SETUP = 16.666, 0.25, 0.20
CLOCK_SLEW = 0.05


def numbers(text):
    return [float(x) for x in re.findall(r"[-\d.eE]+", text)]


def table(block, name):
    m = re.search(name + r"\s*\([^)]*\)\s*\{\s*index_1\s*\(([^)]*)\);\s*index_2\s*\(([^)]*)\);\s*values\s*\((.*?)\);", block, re.S)
    if not m:
        return None
    rows, cols = numbers(m[1]), numbers(m[2])
    v = numbers(m[3].replace("\\", ""))
    return rows, cols, [v[i * len(cols):(i + 1) * len(cols)] for i in range(len(rows))]


def look(t, slew, load):
    rows, cols, v = t
    i = min(max(bisect_right(rows, slew) - 1, 0), len(rows) - 2)
    j = min(max(bisect_right(cols, load) - 1, 0), len(cols) - 2)
    a, b = (slew - rows[i]) / (rows[i + 1] - rows[i]), (load - cols[j]) / (cols[j + 1] - cols[j])
    return (1 - a) * ((1 - b) * v[i][j] + b * v[i][j + 1]) + a * ((1 - b) * v[i + 1][j] + b * v[i + 1][j + 1])


def blocks(text, keyword):
    """(name, body) of every `keyword (name) { ... }` at the top level of text."""
    for m in re.finditer(r"\b" + keyword + r"\s*\(([^)]*)\)\s*\{", text):
        depth, i = 1, m.end()
        while depth:
            c = text[i]
            depth += (c == "{") - (c == "}")
            i += 1
        yield m[1].strip('" '), text[m.end():i - 1]


def library():
    cells = {}
    for name, body in blocks(LIB.read_text(), "cell"):
        pins = {}
        for pin, text in blocks(body, "pin"):
            cap = re.search(r"^\s*capacitance\s*:\s*([\d.eE-]+)", text, re.M)
            arcs = []
            for _, arc in blocks(text, "timing"):
                kind = re.search(r'timing_type\s*:\s*"?(\w+)', arc)
                related = re.search(r'related_pin\s*:\s*"([^"]*)"', arc)
                t = [table(arc, n) for n in ("cell_rise", "cell_fall", "rise_transition", "fall_transition")]
                if related and all(t) and (kind is None or kind[1] in ("combinational", "rising_edge")):
                    sense = re.search(r'timing_sense\s*:\s*"?(\w+)', arc)
                    arcs.append((related[1], sense[1] if sense else "non_unate", t))
            pins[pin] = dict(out="output" in text[:200], cap=float(cap[1]) if cap else 0.0, arcs=arcs)
        cells[name] = dict(area=float(re.search(r"area\s*:\s*([\d.]+)", body)[1]), pins=pins, flop="ff (" in body or "ff(" in body or "latch" in body)
    return cells


def synth(sources, top, out, params=None, defines=()):
    out.mkdir(parents=True, exist_ok=True)
    (out / "abc.constr").write_text("set_driving_cell sg13cmos5l_buf_1\nset_load 10\n")
    sets = " ".join(f"-set {k} {v}" for k, v in (params or {}).items())
    script = f"""read_verilog -sv {' '.join('-D' + d for d in defines)} {' '.join(map(str, sources))}
{'chparam ' + sets + ' ' + top if sets else ''}
synth -flatten -top {top} -noabc
check -assert
dfflibmap -liberty {LIB}
abc -liberty {LIB} -constr {out}/abc.constr -D 6000
clean
write_json {out}/netlist.json
write_verilog -noattr -noexpr {out}/netlist.v
"""
    (out / "synth.ys").write_text(script)
    with (out / "yosys.log").open("w") as log:
        subprocess.run([TOOLS / "yosys", "-s", out / "synth.ys"], stdout=log, stderr=subprocess.STDOUT, check=True)
    return json.loads((out / "netlist.json").read_text())["modules"]


def top_module(modules, top):
    return next(m for n, m in modules.items() if n.lstrip("\\") == top or n.endswith("\\" + top) or f"\\{top}\\" in n)


def sizes(cells):
    """Name of the next stronger version of every cell."""
    family = defaultdict(list)
    for name in cells:
        m = re.fullmatch(r"(.*)_(\d+)", name)
        if m:
            family[m[1]].append((int(m[2]), name))
    return {a[1]: b[1] for f in family.values() for a, b in zip(sorted(f), sorted(f)[1:])}


def improve(mod, cells, passes=60):
    """Make gates on late paths stronger and split wires with many readers, while the worst path gets better."""
    stronger = sizes(cells)
    best, kept, stale = None, None, 0
    fresh = 1 + max(b for net in mod["netnames"].values() for b in net["bits"] if not isinstance(b, str))
    for n in range(passes):
        ends, names, path, _ = analyse(mod, cells)
        total = sum(min(0, e[0]) for e in ends)
        if best is None or (ends[0][0], total) > best:
            best, stale = (ends[0][0], total), 0
            kept = {name: (c["type"], {p: list(b) for p, b in c["connections"].items()}) for name, c in mod["cells"].items()}
        else:
            stale += 1
            if stale == 8:
                break
        late = [e for e in ends if e[0] < ends[0][0] + 0.35][:150]
        slow = defaultdict(float)
        for _, bit, k, _ in late:
            before = None
            for name, kind, t, fan, net in path(bit, k, raw=True):
                if before is not None and name:
                    slow[name, net, fan] = max(slow[name, net, fan], t - before)
                before = t
        for (name, net, fan), took in sorted(slow.items(), key=lambda x: -x[1])[:max(12, len(slow) // 4)]:
            c = mod["cells"][name]
            kind = c["type"].lstrip("\\")
            if kind in stronger:
                c["type"] = stronger[kind]
            elif fan > 12:                     # the strongest gate there is: give half of its readers a buffer of their own
                moved = [(m, p, i) for m, d in mod["cells"].items() for p, bits in d["connections"].items() for i, b in enumerate(bits)
                         if b == net and m != name][: fan // 2]
                for m, p, i in moved:
                    mod["cells"][m]["connections"][p][i] = fresh
                mod["cells"][f"split{fresh}"] = dict(type="sg13cmos5l_buf_8", connections=dict(A=[net], X=[fresh]))
                fresh += 1
    mod["cells"] = {name: dict(type=t, connections=c) for name, (t, c) in kept.items()}


def analyse(mod, cells):
    """Arrival time of every net, rising and falling, in slow-corner nanoseconds. Returns (slack, net, edge, end point) from worst to best, names, a path tracer and sizes."""
    load, drivers, readers, names = defaultdict(float), {}, defaultdict(list), {}
    for n, net in mod["netnames"].items():
        for i, bit in enumerate(net["bits"]):
            if bit not in names or len(n) < len(names[bit]):
                names[bit] = f"{n}[{i}]" if len(net["bits"]) > 1 else n
    area = flops = macros = 0
    for name, c in mod["cells"].items():
        kind = c["type"].lstrip("\\")
        if kind == "$scopeinfo":
            continue
        if kind == MACRO:
            macros += 1
        else:
            area += cells[kind]["area"]
            flops += cells[kind]["flop"]
        for pin, bits in c["connections"].items():
            for i, bit in enumerate(bits):
                if isinstance(bit, str):
                    continue
                is_out = pin == "A_DOUT" if kind == MACRO else cells[kind]["pins"][pin]["out"]
                if is_out:
                    drivers[bit] = (name, kind, pin)
                else:
                    readers[bit].append((name, kind, pin))
                    load[bit] += WIRE + (0.004 if kind == MACRO else cells[kind]["pins"][pin]["cap"])
    at, came = {}, {}                          # net -> ((arrival, slew) rising, falling)
    todo = []
    for port in mod["ports"].values():
        if port["direction"] == "input":
            for bit in port["bits"]:
                at[bit] = ((3.33, 0.1), (3.33, 0.1))
                todo.append(bit)
    waiting = {}
    for name, c in mod["cells"].items():
        kind = c["type"].lstrip("\\")
        if kind == "$scopeinfo":
            continue
        if kind == MACRO:
            for bit in c["connections"]["A_DOUT"]:
                at[bit] = ((3.07 * SLOW, 0.09), (3.0 * SLOW, 0.07))
                todo.append(bit)
        elif cells[kind]["flop"]:
            for pin, p in cells[kind]["pins"].items():
                if p["out"] and c["connections"].get(pin):
                    bit = c["connections"][pin][0]
                    t = next(a for a in p["arcs"] if a[0] in ("CLK", "GATE", "GATE_N"))[2]
                    at[bit] = tuple((look(t[k], CLOCK_SLEW, load[bit]) * SLOW, look(t[k + 2], CLOCK_SLEW, load[bit])) for k in (0, 1))
                    todo.append(bit)
        else:
            waiting[name] = {b for p, b in ((p, b) for p, bits in c["connections"].items() for b in bits)
                             if not isinstance(b, str) and not cells[kind]["pins"][p]["out"]}
            if not waiting[name]:
                todo.append(("cell", name))
    while todo:
        bit = todo.pop()
        fed = [bit[1]] if isinstance(bit, tuple) else [r[0] for r in readers[bit]]
        for name in fed:
            if name not in waiting:
                continue
            waiting[name].discard(bit)
            if waiting[name]:
                continue
            del waiting[name]
            c = mod["cells"][name]
            kind = c["type"].lstrip("\\")
            for pin, p in cells[kind]["pins"].items():
                if not p["out"] or not c["connections"].get(pin):
                    continue
                out = c["connections"][pin][0]
                best = [(0.0, 0.05, None), (0.0, 0.05, None)]
                for related, sense, t in p["arcs"]:
                    src = c["connections"][related][0]
                    if isinstance(src, str):
                        continue
                    for k in (0, 1):
                        for j in {"positive_unate": (k,), "negative_unate": (1 - k,)}.get(sense, (0, 1)):
                            when, slew = at[src][j]
                            arrival = when + look(t[k], slew, load[out]) * SLOW
                            if arrival > best[k][0]:
                                best[k] = (arrival, look(t[k + 2], slew, load[out]), (src, j))
                at[out] = tuple(b[:2] for b in best)
                came[out] = tuple(b[2] for b in best) + (name, kind)
                todo.append(out)
    if waiting:
        raise RuntimeError(f"a loop of gates: {list(waiting)[:3]}")
    ends = []
    for bit, rs in readers.items():
        for name, kind, pin in rs:
            if (kind == MACRO and pin != "A_CLK") or (kind != MACRO and cells[kind]["flop"] and pin not in ("CLK", "GATE", "GATE_N", "RESET_B", "SET_B")):
                k = max((0, 1), key=lambda k: at[bit][k][0])
                ends.append((PERIOD - UNCERTAINTY - (0.5 if kind == MACRO else SETUP) - at[bit][k][0], bit, k, f"{kind.replace('sg13cmos5l_', '')}.{pin} {name if kind == MACRO else ''}"))
    ends.sort(key=lambda e: e[0])

    def path(bit, k, raw=False):
        out = []
        if raw:
            while bit in came and came[bit][k]:
                out.append((came[bit][2], came[bit][3], at[bit][k][0], len(readers[bit]), bit))
                bit, k = came[bit][k]
            return [(None, None, at[bit][k][0], 0, bit)] + out[::-1]
        while bit in came and came[bit][k]:
            out.append((names.get(bit, str(bit)), came[bit][3].replace("sg13cmos5l_", ""), round(at[bit][k][0], 2), len(readers[bit])))
            bit, k = came[bit][k]
        out.append((names.get(bit, str(bit)), drivers.get(bit, ("", "port", ""))[1].replace("sg13cmos5l_", ""), round(at[bit][k][0], 2), len(readers[bit])))
        return out[::-1]
    return ends, names, path, dict(cell_area=round(area), flops=flops, macros=macros, area=round(area + macros * MACRO_AREA))


def report(title, modules, top, cells, shown=3):
    mod = top_module(modules, top)
    first = analyse(mod, cells)[0][0][0]
    improve(mod, cells)
    ends, names, path, size = analyse(mod, cells)
    print(f"{title}: estimated slack {ends[0][0]:.2f} ns at 60 MHz, slow corner ({first:.2f} before resizing). {size['cell_area']:,} um2 of cells, {size['flops']} flops, {size['macros']} memories, "
          f"{size['area']:,} um2 in all. {sum(e[0] < 0 for e in ends)} of {len(ends)} end points late")
    seen = set()
    for slack, bit, k, end in ends:
        key = re.sub(r"\d+", "#", names.get(bit, "?")) + end
        if key in seen:
            continue
        seen.add(key)
        steps = path(bit, k)
        print(f"  {slack:6.2f}  to {names.get(bit, bit)} ({end.strip()}), {len(steps) - 1} cells: " +
              " > ".join(f"{n.split('.')[-1] if not n.startswith('$') else '.'}<{c} {t} x{f}>" for n, c, t, f in steps[:: max(1, len(steps) // 14)]))
        if len(seen) == shown:
            break
    return ends[0][0], size


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--groups", type=int, default=3)
    a.add_argument("--lanes", type=int, default=4)
    a.add_argument("--s7", type=Path, help="also measure layout S7's source, to check the estimate")
    a.add_argument("--shown", type=int, default=3)
    a = a.parse_args()
    cells = library()
    if a.s7:
        top = re.search(r"^module\s+(tt_um_\w+)", a.s7.read_text(), re.M)[1]
        report("S7 source", synth([a.s7], top, ROOT / "build/sta/s7"), top, cells, a.shown)
    out = ROOT / f"build/sta/g{a.groups}l{a.lanes}"
    modules = synth([ROOT / "chip/rtl" / n for n in ("macro.sv", "lane_group.sv", "tt_lanes.sv")], "tt_um_lanes", out, dict(GROUPS=a.groups, LANES=a.lanes))
    report(f"{a.groups} groups of {a.lanes}", modules, "tt_um_lanes", cells, a.shown)


if __name__ == "__main__":
    main()
