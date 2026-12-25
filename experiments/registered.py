"""Registered-data candidate derived from the frozen Extended G3 source."""
from argparse import ArgumentParser
import shutil
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from physical import pin_windows as pw, release
from v2 import physical as phy
from v2 import gate_matrix
from v2.sim import ROOT
from v2.physical import once

WORK = ROOT / "build/registered"
BANK = ROOT / "experiments/registered_ports.sv"
PROOF = ROOT / "formal/release.sv"
BASE = ROOT / "v2/rtl/reaction.sv"
TOP = ROOT / "v2/rtl/tt_lanes.sv"


def engine():
    # Keep the original shift assignments intact. The independent next-bit
    # prediction must agree with the bit actually driven after every launch.
    rtl = once(BASE.read_text(), "output wire reply, driving,", "output wire reply, driving, next_reply,")
    return once(rtl, "    assign reply = !drain && out_bit;", """    assign reply = !drain && out_bit;
    wire will_load = emit_result && selected && !discard && !idle_limit && !(pending && rise);
    wire will_shift = selected && ready && !idle_limit && fall && enabled && !done && nout != 0;
    wire first = little ? result[0] : result[last_out];
    wire shifted = little ? shifter[1] : shifter[6];
    assign next_reply = !drain && (will_load ? first : will_shift ? shifted : out_bit);""")


def design():
    rtl = once(phy.fixed_rtl("extended", 3), BASE.read_text(), engine() + "\n" + BANK.read_text())
    rtl = once(rtl, "meta, sensed, earlier, level, enable;", "meta, sensed, earlier;")
    rtl = once(rtl, "wire reply, driving, config_ok,", "wire reply, next_reply, driving, config_ok,")
    rtl = once(rtl, ".reply(reply),", ".reply(reply), .next_reply(next_reply),")
    a = rtl.index("    wire [6:0] cpu_drive")
    b = rtl.index("    reg [15:0] clock;", a)
    rtl = rtl[:a] + """    wire [6:0] level, enable, drive;
    assign uio_out = {1'b0, level};
    assign uio_oe = {1'b0, drive};

""" + rtl[b:]
    a = rtl.index("        if (clear) begin\n            level <= uio_out")
    b = rtl.index("        clock <= run ?", a)
    rtl = rtl[:a] + rtl[b:]
    return once(rtl, "    always @(posedge clk) begin\n        meta <=", """    registered_ports bank(.clk(clk), .clear(clear), .run(run),
        .loading(payload && where[5:4] == 2), .driving(driving), .next_reply(next_reply),
        .part(part), .host(ui_in[6:0]), .owned(owned), .next_level(next_level),
        .next_enable(next_enable), .level(level), .enable(enable), .drive(drive));
    always @(posedge clk) begin
        meta <=""")


def prove():
    WORK.mkdir(exist_ok=True, parents=True)
    (WORK / "engine.sv").write_text(engine())
    (WORK / "harness.sv").write_bytes(PROOF.read_bytes())
    bank = BANK.read_text()
    runs = {"clear_fault": once(bank, "level <= level & drive;", "level <= 0;"),
            "reply_fault": once(bank, "{7{next_reply}}", "{7{!next_reply}}"),
            "clean": bank}
    checks = {}
    for name, code in runs.items():
        (WORK / "bank.sv").write_text(code)
        cmd = ("read_verilog -formal -sv engine.sv bank.sv harness.sv; "
               "prep -flatten -top release_check; chformal -lower; memory_map; opt_clean; "
               "select -assert-count 4 t:$assert; "
               "sat -prove-asserts -timeout 120 -show-ports "
               + ("-tempinduct -seq 2 -maxsteps 8 -verify" if name == "clean" else
                  f"-seq 8 -falsify -dump_vcd {name}.vcd"))
        log = WORK / f"{name}.log"
        with log.open("w") as stream:
            p = subprocess.run(["yosys", "-Q", "-T", "-p", cmd], cwd=WORK, timeout=240,
                               stdout=stream, stderr=subprocess.STDOUT)
        result = log.read_text()
        expected = ("Induction step proven: SUCCESS!" if name == "clean" else
                    "SAT proof finished - model found: FAIL!")
        if p.returncode or result.count(expected) != 1:
            raise RuntimeError(result[-1300:])
        checks[name] = dict(result="proved by induction" if name == "clean" else "counterexample",
                            bank_sha256=sha256(code.encode()).hexdigest())
        print(name, expected, flush=True)
    data = dict(inputs=inputs(), assertions=4, solver=subprocess.check_output(["yosys", "-V"], text=True).strip(),
                runs=checks, scope="static profile, synchronized reaction unit and registered port bank")
    save(WORK / "proof.json", data)
    return data


def mapping():
    WORK.mkdir(exist_ok=True, parents=True)
    (WORK / "project.sv").write_text(design())
    (WORK / "cells.lib").write_bytes(phy.LIB.read_bytes())
    (WORK / "abc.constr").write_text("set_driving_cell sg13cmos5l_buf_1\nset_load 10\n")
    (WORK / "map.ys").write_text(phy.SCRIPT + "write_json net.json\n")
    with (WORK / "map.log").open("w") as log:
        subprocess.run(["yosys", "-s", "map.ys"], cwd=WORK, stdout=log,
                       stderr=subprocess.STDOUT, check=True, timeout=300)
    timing = WORK / "timing"
    dest = timing / "registered-g3"
    dest.mkdir(exist_ok=True, parents=True)
    for name in ("sta.sh", "timing.py", "mapped.tcl", "pin_windows.py"):
        shutil.copyfile(ROOT / "physical" / name, timing / name)
    shutil.copyfile(WORK / "mapped.v", dest / "mapped.v")
    save(timing / "maps.json", {"registered-g3": phy.digest(WORK / "mapped.v")})
    print(area(), flush=True)


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def read(path):
    return json.loads(path.read_text())


def inputs():
    return {str(p.relative_to(ROOT)): phy.digest(p) for p in
            (Path(__file__).resolve(), BANK, PROOF, BASE, TOP, Path(phy.__file__).resolve(),
             Path(release.__file__).resolve(), ROOT / "physical/timing.py", ROOT / "physical/sta.sh")}


def area():
    return phy.area(read(WORK / "stats.json")["design"], 3)


def direct_q(module):
    pins = module["ports"]["uio_out"]["bits"]
    clk = module["ports"]["clk"]["bits"]
    release.check(len(pins) == 8 and pins[-1] == "0" and len(set(pins[:7])) == 7, "wrong pin bus")
    drivers = []
    for bit in pins[:7]:
        cell, = (c for c in module["cells"].values() if c["connections"].get("Q") == [bit])
        ports = cell["connections"]
        release.check(cell["type"] == "sg13cmos5l_dfrbpq_1" and ports["CLK"] == clk
                      and ports["RESET_B"] == ["1"], "output is not a single synchronous Q")
        drivers.append(bit)
    return drivers


def check_releases():
    """Replay the same STOP/reset/disable/deselect edges on actual mapped gates."""
    stream, cases = release.vectors()
    net = WORK / "mapped.v"
    cmd = ["iverilog", "-g2012", "-s", "gatecheck", "-o", "release", ROOT / "tests/gatecheck.sv",
           *release.CELLS, release.RAM, net]
    subprocess.run(cmd, cwd=WORK, check=True)
    (WORK / "input").write_text("".join(f"{a:02x}{b:02x}{c:02x}\n"
        for c, b, a in zip(stream[::3], stream[1::3], stream[2::3])))
    subprocess.run(["vvp", "release"], cwd=WORK, check=True)
    lines = (WORK / "out").read_text().splitlines()
    release.check(len(lines) * 3 == len(stream), "partial release replay")
    for case in cases:
        t, mask = case["edge"], 1 << case["pin"]
        before, after = [[int(x, 2) for x in line.split()[:2]] for line in lines[t:t+2]]
        release.check(before == [mask * case["bit"], mask] and after == [0, 0], "wrong release at " + str(case))
    save(WORK / "stops.json", dict(cases=len(cases), clocks=len(lines), netlist_sha256=phy.digest(net),
                                    stimulus_sha256=sha256(stream).hexdigest()))


def validate(data):
    check = release.check
    proof = data["proof"]
    check(proof["inputs"] == inputs() and proof["assertions"] == 4 and
          proof["scope"] == "static profile, synchronized reaction unit and registered port bank"
          and proof["runs"]["clean"] == dict(result="proved by induction", bank_sha256=phy.digest(BANK))
          and set(proof["runs"]) == {"clean", "clear_fault", "reply_fault"}
          and all(proof["runs"][k]["result"] == "counterexample" for k in ("clear_fault", "reply_fault")),
          "release proof incomplete")
    check(data["rtl_sha256"] == sha256(design().encode()).hexdigest()
          and data["library_sha256"] == read(ROOT / "evidence/physical.json")["library_sha256"]
          and data["area"]["macros"] == 3 and data["area"]["flops"] == 3082
          and len(set(data["direct_q"])) == len(data["direct_q"]) == 7, "wrong mapped candidate")
    ref = read(ROOT / "evidence/route.json")["repaired"]["gates"]
    net = data["netlist_sha256"]
    check(all(data["gates"][k] == ref[k] for k in ("frames", "clocks", "stimulus_sha256"))
          and data["gates"]["netlist_sha256"] == net
          and data["gates"]["level"] == "zero-delay registered candidate, behavioral SRAM", "gate replay mismatch")
    stream, cases = release.vectors()
    check(data["stops"] == dict(cases=len(cases), clocks=len(stream)//3, netlist_sha256=net,
                                 stimulus_sha256=sha256(stream).hexdigest()), "release replay mismatch")
    timing, windows = data["timing"], data["windows"]
    name = "registered-g3"
    entry = timing["rows"][name]
    check(entry["netlist_sha256"] == windows["netlist_sha256"] == net and windows["variant"] == name and
          windows["checker_sha256"] == phy.digest(Path(pw.__file__)) and
          windows["constraints_sha256"] == timing["constraints_sha256"] == phy.digest(ROOT / "physical/mapped.tcl")
          and set(entry["corners"]) == set(windows["corners"]) == set(pw.CORNERS)
          and timing["level"] == "mapped gates, ideal clock, no routing" and not data["routed"],
          "mixed timing experiments")
    reference = read(ROOT / "evidence/physical-timing.json")["rows"]["extended-g3"]["corners"]
    for c, sta in entry["corners"].items():
        result = windows["corners"][c]
        check(all(sta[k] == result[k] == reference[c][k] for k in ("cells_sha256", "sram_sha256"))
              and sta["setup_ns"] > 0 > sta["hold_ns"] and sta["electrical_violations"] == 16,
              "missing timing limitations")
        check([p["pin"] for p in result["pins"]] == list(range(7)), "missing mapped pin")
        for p in result["pins"]:
            check(all(p[k] == v for k, v in pw.margins(p["arrivals_ns"]).items()), "wrong port margin")


def collect():
    release.check((WORK / "project.sv").read_text() == design(), "stale mapped source")
    data = dict(proof=read(WORK / "proof.json"), area=area(), gates=read(WORK / "gates.json"),
                stops=read(WORK / "stops.json"), direct_q=direct_q(read(WORK / "net.json")["modules"][phy.TOP]),
                rtl_sha256=phy.digest(WORK / "project.sv"), netlist_sha256=phy.digest(WORK / "mapped.v"),
                library_sha256=phy.digest(WORK / "cells.lib"), timing=read(WORK / "timing/timing.json"),
                windows=read(WORK / "timing/windows/windows.json"), routed=False)
    validate(data)
    save(WORK / "registered.json", data)


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("stage", choices=("prove", "map", "gates", "collect"))
    args = ap.parse_args()
    if args.stage == "prove":
        prove()
    elif args.stage == "map":
        mapping()
    elif args.stage == "gates":
        check_releases()
        save(WORK / "gates.json", gate_matrix.replay(WORK / "mapped.v",
                                                    "zero-delay registered candidate, behavioral SRAM"))
    else:
        collect()
