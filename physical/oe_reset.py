"""Prove the seven physical OE register inputs safe on synchronous reset.

Cut every flop and SRAM output to a free bit. Keep the complete transitive
fanin of each OE D pin, including any redundant, reset-dominant guard.
"""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import re
import shutil
import subprocess

from experiments import registered_oe as oe
from physical import oe_waveforms as wave
from physical.eco import connectivity
from v2 import physical as phy

check = oe.require
GUARD = "sg13cmos5l_nor2b_1"


def extract(mod, launch):
    cells = mod["cells"]
    driven, free, state = {}, set(), Counter()
    for name, cell in cells.items():
        pins, kind = cell["connections"], cell["type"]
        if kind == phy.CELL or kind.startswith("sg13cmos5l_df"):
            port = "A_DOUT" if kind == phy.CELL else "Q"
            check(len(pins[port]) == (32 if port == "A_DOUT" else 1), "wrong state width")
            state[port] += len(pins[port])
            free.update(pins[port])
            continue
        for port in ("X", "Y", "L_HI", "L_LO"):
            if port in pins and pins[port]:
                bit, = pins[port]
                check(bit not in driven, "multiple drivers")
                driven[bit] = (kind, port, pins)
    check(state["A_DOUT"] == 96 and state["Q"] > 3000, "missing state cut")
    for port in mod["ports"].values():
        if port["direction"] == "input":
            free.update(port["bits"])
    check(not free.intersection(driven), "driven free bit")
    inst, todo, seen, inputs = [], set(), set(), set()

    def use(bit):
        check(type(bit) is int, "unknown bit or unverified constant")
        if bit in free:
            inputs.add(bit)
        elif bit not in seen:
            check(bit in driven and bit not in todo, "floating node or combinational loop")
            todo.add(bit)
            kind, output, pins = driven[bit]
            check(re.fullmatch("sg13cmos5l_[a-z0-9_]+", kind), "unknown cell")
            args = []
            for pin, bits in sorted(pins.items()):
                b, = bits
                signal = f"w{b}" if pin == output else use(b)
                args.append(f".{pin}({signal})")
            inst.append(f"  {kind} i{bit} (" + ",".join(args) + ");")
            seen.add(bit)
            todo.remove(bit)
        return f"w{bit}"

    enable = []
    for i in range(7):
        cell = cells[launch[f"uio_oe[{i}]"]]
        check(cell["type"] == "sg13cmos5l_dfrbpq_1", "wrong launch cell")
        enable.append(use(cell["connections"]["D"][0]))
    rst, ena = (use(mod["ports"][key]["bits"][0]) for key in ("rst_n", "ena"))
    mismatch = []
    guards = {}
    for name, cell in sorted(cells.items()):
        if not name.startswith("eco_guard"):
            continue
        pins = cell["connections"]
        check(cell["type"] == GUARD and set(pins) == {"Y", "A", "B_N"}, "unknown guard logic")
        old, new = (use(pins[p][0]) for p in ("B_N", "Y"))
        check(new in enable and old != new, "guard is not immediately before an OE flop")
        guards[name] = enable.index(new)
        mismatch.append(f"({new} ^ {old})")
    lines = [f"module proof(input [{len(inputs)-1}:0] any, output bad, control);"]
    lines.extend(f"  wire w{b};" for b in sorted(seen | inputs))
    lines.extend(f"  assign w{b} = any[{i}];" for i, b in enumerate(sorted(inputs)))
    lines.extend(inst)
    lines.append(f"  wire reset = !{rst} || !{ena};")
    lines.append("  wire [6:0] d = {" + ",".join(reversed(enable)) + "};")
    lines.append("  assign bad = " + " | ".join(["(reset && |d)", *mismatch]) + ";")
    lines.append("  assign control = reset && |(d | 7'b1);")
    lines.append("endmodule")
    return "\n".join(lines)+"\n", dict(free_inputs=len(inputs), gates=len(inst), cuts=dict(state), guards=guards)


def prove(net, work):
    work.mkdir(exist_ok=True, parents=True)
    _, _, structure = wave.structure(net)
    source, report = extract(connectivity.load(net), structure["launch"])
    (work/"proof.v").write_text(source)
    shutil.copyfile(phy.LIB, work/"cells.lib")
    command = ("read_liberty -ignore_miss_func -ignore_miss_dir -ignore_miss_data_latch "
               "-ignore_buses cells.lib; read_verilog proof.v; prep -flatten -top proof; "
               "check -assert; sat -falsify -prove control 0; sat -verify -prove bad 0")
    log = work / "reset.log"
    with log.open("w") as out:
        result = subprocess.run(["yosys", "-Q", "-T", "-p", command], cwd=work, stdout=out,
                                stderr=subprocess.STDOUT, timeout=180)
    text = log.read_text()
    check(not result.returncode and text.count("model found: FAIL!") == 1
          and text.count("no model found: SUCCESS!") == 1, f"reset proof failed, inspect {log}")
    report.update(netlist_sha256=phy.digest(net), library_sha256=phy.digest(phy.LIB),
                  cone_sha256=phy.digest(work/"proof.v"), reset_and_disable=True,
                  guard_equivalence=True, stuck_enable_rejected=True)
    oe.save(work/"reset.json", report)
    print(report)
    return report


def cold(net, work):
    """Run fresh four-state power-ups, without initializing internal storage."""
    from physical import release
    work.mkdir(exist_ok=True, parents=True)
    # Instantiate one DUT and start a fresh simulator process for each
    # power-up. Probe immediately after each of the first two rising edges.
    tb = """\x60timescale 1ns/1ps
module cold;
    reg clk = 0;
    reg [1:0] ctl;
    reg [7:0] ui, pad;
    wire [7:0] oe;
    tt_um_lanes dut(.clk(clk),.rst_n(ctl[0]),.ena(ctl[1]),.ui_in(ui),.uio_in(pad),
                    .uo_out(),.uio_oe(oe),.uio_out());
    initial begin
        if (!$value$plusargs("ctl=%b",ctl)) $fatal(1);
        if (!$value$plusargs("ui=%b",ui)) $fatal(1);
        if (!$value$plusargs("pad=%b",pad)) $fatal(1);
        #10; clk = 1; #10; $display("sample %b",oe); clk = 0;
        #10; clk = 1; #10; $display("sample %b",oe);
        $finish;
    end
endmodule
"""
    (work/"cold.sv").write_text(tb)
    subprocess.run(["iverilog", "-g2012", "-s", "cold", "-o", "cold", "cold.sv",
                    *release.CELLS, release.RAM, net], cwd=work, check=True, timeout=180)
    rows = []
    for ctl in ("10", "01", "00"):
        for ui, pad in (("00000000", "00000100"), ("11111111", "11111111"), ("x"*8, "x"*8)):
            p = subprocess.run(["vvp", "cold", "+ctl="+ctl, "+ui="+ui, "+pad="+pad],
                               cwd=work, check=True, capture_output=True, text=True, timeout=120)
            samples = re.findall(r"^sample ([01xz]{8})$", p.stdout, re.M)
            check(len(samples) == 2 and samples[1] == "00000000", "incomplete or failed reset")
            rows.append(dict(ctl=ctl, ui=ui, pad=pad, first=samples[0], second=samples[1]))
    report = dict(netlist_sha256=phy.digest(net), harness_sha256=phy.digest(work/"cold.sv"),
                  rows=rows, unknown_first=sum(r["first"] != "00000000" for r in rows))
    oe.save(work/"cold.json", report)
    print(report["unknown_first"], [r["first"] for r in rows], flush=True)
    return report


def compare(before, after, proof):
    """Remove only proven transparent guards, then check every signal terminal."""
    check(proof["netlist_sha256"] == phy.digest(after) and proof["guard_equivalence"] is True
          and proof["reset_and_disable"] is True and proof["stuck_enable_rejected"] is True,
          "missing equivalence proof")
    original, old = connectivity.signature(connectivity.load(before))
    mod = connectivity.load(after)
    _, _, structure = wave.structure(after)
    seen = {}
    for name, pin in proof["guards"].items():
        cell = mod["cells"].pop(name)
        port = structure["launch"][f"uio_oe[{pin}]"]
        flop = mod["cells"][port]["connections"]
        p = cell["connections"]
        check(name == f"eco_guard{pin}" and cell["type"] == GUARD and p["Y"] == flop["D"]
              and set(p) == {"Y", "A", "B_N"}, "wrong guard")
        # If Y drives anything else, its other terminals will be disconnected
        # from the original net and the full connection signatures will differ.
        flop["D"] = p["B_N"]
        seen[name] = cell["type"]
    candidate, buffers = connectivity.signature(mod)
    check(not old and original == candidate, f"changed {len(original ^ candidate)} functional nets")
    return dict(original_sha256=phy.digest(before), repaired_sha256=phy.digest(after),
                checker_sha256=phy.digest(Path(connectivity.__file__)), guards=seen, added=buffers,
                nets=len(original), terminals=sum(len(x) for _, x in original))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("netlist", type=Path)
    parser.add_argument("work", type=Path)
    options = parser.parse_args()
    net, work = options.netlist.resolve(), options.work.resolve()
    prove(net, work)
    check(cold(net, work)["unknown_first"] == 0, "unknown or active first reset enable")
