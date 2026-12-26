"""Translate the pinned OpenSTA SDF to explicit nets and Icarus specify paths.

Use the routed netlist as the connectivity authority. Require an exact match
between every SDF endpoint and its Verilog net. This is a propagation model,
not a simulator for recovery, setup, hold or pulse rejection timing checks.
"""
from collections import Counter
import re

from experiments.registered_oe import require
from v2.physical import digest

LIB = "sg13cmos5l_"
MEM = "RM_IHPSG13_1P_256x32_c2_bm_bist"
DFF = LIB + "dfrbpq_1"
SKIP = {"decap_4", "decap_8", "fill_1", "fill_2"}


def delay(pair, column):
    require(re.fullmatch(r"\([\d.:]*\)(?: \([\d.:]+\))?\){1,2}", pair) is not None,
            "unsupported SDF delay " + pair)
    numbers = re.findall(r"\(([\d.:]*)\)", pair)
    require(len(numbers) in (1, 2), "invalid delay: " + pair)
    def ps(triple):
        parts = triple.split(":")
        require(len(parts) == 3 and all(re.fullmatch(r"\d+\.\d{3}", value) for value in parts),
                "bad triplet " + triple)
        return int(parts[column].replace(".", ""))
    if not numbers[0]:
        # Only the inactive, tied-high reset pin of the DFF has a missing rise.
        require(numbers == ["", "0.000:0.000:0.000"], "missing cell timing")
        return 0, 0
    return ps(numbers[0]), ps(numbers[-1])


def read_sdf(path, column):
    text = path.read_text()
    require('(DESIGN "tt_um_lanes")' in text and "(TIMESCALE 1ns)" in text and
            "(DIVIDER .)" in text and column in (0, 1, 2), "unexpected SDF header")
    links, cells = {}, {}
    _, top, *blocks = text.split("\n (CELL\n")
    for src, dst, pair in re.findall(r"\(INTERCONNECT (\S+) (\S+) (.+)", top):
        require(dst not in links and "()" not in pair, "bad wire " + dst)
        links[dst] = src, delay(pair, column)
    arc_count = 0
    for block in blocks:
        model, name = re.search(r'\(CELLTYPE "(\w+)"\)\s+\(INSTANCE (\w+)\)', block).groups()
        require(name not in cells, "duplicate SDF driver")
        block = block.split("(TIMINGCHECK", 1)[0]
        arcs = []
        for cond, pin, out, pair in re.findall(
                r"(?:\(COND (.+)\n +)?\(IOPATH (\w+) ([\w\[\]]+) (.+)", block):
            require(re.fullmatch(r"[A-Z0-9_() '&=!|b]*", cond) and
                    ("()" not in pair or (model == DFF and pin == "RESET_B")), "bad arc " + name)
            arcs.append((pin, out, cond, delay(pair, column)))
        require(arcs and sum(bool(a[2]) for a in arcs) == block.count("(COND "), "condition " + name)
        require(len({a[:3] for a in arcs}) == len(arcs), "duplicate arc " + name)
        cells[name] = model, tuple(arcs)
        arc_count += len(arcs)
    require(len(links) == text.count("(INTERCONNECT ") and arc_count == text.count("(IOPATH ")
            and len(cells)+1 == text.count("(CELL\n"), "incomplete annotation")
    return cells, links, arc_count


def netlist(path):
    text = path.read_text()
    nodes = {}
    for model, name, ports in re.findall(r"^ (\w+) (\w+) \(([^;]*)\);", text, re.M):
        if model.removeprefix(LIB) in SKIP:
            continue
        require(name not in nodes, "duplicate instance " + name)
        pins = {}
        for port, signal in re.findall(r"\.(\w+)\(([^()]*)\)", ports):
            bits = signal.strip().strip("{}").split(",")
            for i, bit in enumerate(reversed(bits)):
                key = port if len(bits) == 1 else f"{port}[{i}]"
                pins[key] = bit.strip().lstrip("\\")
        require(bool(pins), "missing cell pins " + name)
        nodes[name] = model, pins
    nets = {f"{name}.{key}": signal for name, (_, pins) in nodes.items() for key, signal in pins.items()}
    nets.update(re.findall(r"^ assign (\S+) = (\S+);", text, re.M))
    return nodes, nets


def wrapper(index, model, arcs, ports):
    """One cached wrapper for each distinct combinational delay table."""
    require(re.fullmatch(r"sg13cmos5l_(?:buf|inv|dlygate4sd3|mux[24]|a2[12]1?o[i]?|o21ai|"
                         r"(?:x?n?or|x?n?and)[234]b?)_\d+", model) is not None,
            "unsupported combinational cell " + model)
    out, = {a[1] for a in arcs}
    ins = [p for p in ports if p != out]
    require({a[0] for a in arcs if not a[2]} == set(ins), "missing base arc " + model)
    lines = [f"module path{index}(output {out}, input {', '.join(ins)});", "wire raw;",
             f"{model} cell0(.{out}(raw), " + ", ".join(f".{p}({p})" for p in ins) + ");",
             f"buf ({out}, raw);", "specify"]
    for pin, _, cond, pair in arcs:
        conditional = any(p == pin and condition for p, _, condition, _ in arcs)
        prefix = f"if ({cond}) " if cond else "ifnone " if conditional else ""
        lines.append(f"  {prefix}({pin} => {out}) = {pair};")
    return "\n".join(lines + ["endspecify", "endmodule"])


def emit(net, sdf, column, work):
    cells, links, arcs = read_sdf(sdf, column)
    nodes, nets = netlist(net)
    require(set(cells) == {n for n, (m, _) in nodes.items() if m not in (LIB+"tiehi", LIB+"tielo", LIB+"antennanp")},
            "netlist/SDF cell mismatch")
    for dest, (src, _) in links.items():
        require(nets.get(dest, dest) == nets.get(src, src), f"wire mismatch {src} -> {dest}")
    # Scalar internal names preserve even the escaped and bus-indexed nets.
    labels, wrappers, body, paths = {}, {}, [], []
    driven = set()
    def name(sig):
        if "." not in sig:
            return sig
        return labels.setdefault(sig, "n" + str(len(labels)))
    def wire(src, dst, pair):
        body.append(f"assign #{pair} {dst} = {src};")
    for dst, (src, pair) in links.items():
        wire(name(src), name(dst), pair)
    endpoints = set()
    for inst, (model, pins) in nodes.items():
        if model == LIB+"antennanp":
            endpoints.add(inst+".A")
            continue
        if model in (LIB+"tiehi", LIB+"tielo"):
            key, = pins
            out = inst+"."+key
            driven.add(out)
            body.append(f"assign {name(out)} = 1'b{int(key == 'L_HI')};")
            continue
        kind, table = cells[inst]
        require(kind == model, "model " + inst)
        outs = {pin for _, pin, _, _ in table}
        for pin in pins:
            sig = inst+"."+pin
            (driven if pin in outs else endpoints).add(sig)
        if model == MEM:
            # The negative control changes *only* SRAM read latency. Keep
            # the same binary, unmodified vectors and functional SRAM.
            outputs = f"q_{inst}"
            body.append(f"wire [31:0] {outputs}, late_{inst}; assign #30000 late_{inst} = {outputs};")
            body.append(f"wire [31:0] data_{inst} = inject ? late_{inst} : {outputs};")
            groups = {}
            for pin in pins:
                port = pin.split("[")[0]
                if pin not in outs:
                    groups.setdefault(port, []).append(name(inst+"."+pin))
            args = []
            for port, bits in groups.items():
                arg = bits[0] if len(bits) == 1 else "{" + ",".join(reversed(bits)) + "}"
                args.append(f".{port}({arg})")
            body.append(f"{model} {inst}(.A_DOUT({outputs}), " + ",".join(args) + ");")
            require(len(table) == len(outs) == 32, "SRAM lanes")
            for pin, out, cond, pair in table:
                require(pin == "A_CLK" and out.startswith("A_DOUT[") and not cond, "SRAM path")
                wire("data_" + inst + out[6:], name(inst+"."+out), pair)
        elif model == DFF:
            require([a[:3] for a in table] == [("CLK","Q",""),("RESET_B","Q","")] and
                    nodes[links[inst+".RESET_B"][0].split(".")[0]][0] == LIB+"tiehi", "active reset")
            # The foundry DFF uses this same UDP. Bypass the library's
            # delayed_CLK/D timing-check arguments, unsupported by Icarus.
            raw = "q_"+inst
            body.append(f"wire {raw}; ihp_dff_r {inst}({raw},1'b0,{name(inst+'.CLK')},"
                        f"{name(inst+'.D')},~{name(inst+'.RESET_B')},1'b0);")
            wire(raw, name(inst+".Q"), table[0][3])
        else:
            key = model, table
            if key not in wrappers:
                wrappers[key] = len(wrappers)
                paths.append(wrapper(wrappers[key], model, table, pins))
            args = ",".join(f".{p}({name(inst+'.'+p)})" for p in pins)
            body.append(f"path{wrappers[key]} {inst}({args});")
    require({d for d in links if "." in d} == endpoints and
            {src for src, _ in links.values() if "." in src} <= driven,
            "unconnected annotated endpoints")
    require({d for d in links if "." not in d} ==
            {f"{port}[{i}]" for port in ("uo_out","uio_oe","uio_out") for i in range(8)}, "top outputs")
    header = ["\x60timescale 1ps/1ps"] + paths + [
        "module tt_um_lanes(input clk,rst_n,ena,input [7:0] ui_in,uio_in,output [7:0] uo_out,uio_out,uio_oe);",
        'reg inject; initial inject = $test$plusargs("ram_fault");']
    (work/"timed.sv").write_text("\n".join(header + [f"wire {n};" for n in labels.values()] +
                                         body + ["endmodule\n"]))
    counts = Counter(m for m, _ in cells.values())
    return dict(cells=len(cells), interconnect=len(links), iopaths=arcs, flops=counts[DFF],
                memory_bits=32*counts[MEM], tables=len(wrappers),
                nonzero_wires=sum(max(t)>0 for _,t in links.values()),
                sdf_sha256=digest(sdf), net_sha256=digest(net))
