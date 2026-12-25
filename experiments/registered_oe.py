"""Build and test the register-at-both-outputs experiment without changing the routed RTL."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess

from experiments import registered
from formal import integrated
from physical import pin_windows as pw
from v2 import gate_matrix, physical as phy
from v2.physical import ROOT, once, digest
from v2.sim import RAM

WORK = ROOT / "build/registered-oe"
BANK = ROOT / "experiments/registered_oe.sv"
NAME = "registered-oe-g3"


def design():
    rtl = once(registered.design(), registered.BANK.read_text(), BANK.read_text())
    rtl = once(rtl, "output wire reply, driving, next_reply,",
               "output wire reply, driving, next_reply, next_driving,")
    rtl = once(rtl, "    assign next_reply = !drain && (will_load ? first : will_shift ? shifted : out_bit);",
               """    wire next_bit = will_load ? first : will_shift ? shifted : out_bit;
    wire keep_driving = enabled && selected && ready && !idle_limit && !(fall && done);
    assign next_reply = !drain && next_bit;
    assign next_driving = active && !clear && (will_load || keep_driving) && !(drain && next_bit);""")
    rtl = once(rtl, "wire reply, next_reply, driving,", "wire reply, next_reply, next_driving, driving,")
    rtl = once(rtl, ".reply(reply), .next_reply(next_reply),",
               ".reply(reply), .next_reply(next_reply), .next_driving(next_driving),")
    valid = "image && configured && |loaded && header == 0 && part == 0 && profile_ok"
    rtl = once(rtl, "run <= " + valid + ";", "run <= starting;")
    rtl = once(rtl, "    always @(posedge clk) begin\n        if (clear || new_image) begin\n            profile_seen",
               f"""    wire starting = start && !run && {valid};
    wire [6:0] start_mask = profile_valid ? (7'b1 << profile[11:9]) : 0;
    always @(posedge clk) begin
        if (clear || new_image) begin
            profile_seen""")
    rtl = once(rtl, "registered_ports bank(", "registered_oe bank(.starting(starting), .start_mask(start_mask), ")
    return once(rtl, ".driving(driving), .next_reply(next_reply),",
                ".next_driving(next_driving), .next_reply(next_reply),")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def read(path):
    return json.loads(path.read_text())


def rtl_exe():
    src = design()
    dest = WORK / ("sim-" + sha256(src.encode() + RAM.read_bytes() +
                                     (ROOT / "tests/pins.cpp").read_bytes()).hexdigest()[:16])
    exe = dest / "Vtt_um_lanes"
    if not exe.exists():
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "project.sv").write_text(src)
        with (dest / "build.log").open("w") as log:
            subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "3", "-DSIM",
                            "--Mdir", dest, "--top-module", "tt_um_lanes", "-Wno-fatal",
                            dest / "project.sv", RAM, ROOT / "tests/pins.cpp"],
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=240)
    return exe


def proof():
    """Include all six original invariants and compare every OE to the reference equation."""
    WORK.mkdir(parents=True, exist_ok=True)
    reference = """    always @* if (past_valid)
        assert(uio_oe == {1'b0, ((enable & ~owned) | ({7{driving}} & owned)) & {7{run}}});
"""
    for name in ("fault", "clean"):
        folder = WORK / name
        folder.mkdir(exist_ok=True)
        src = integrated.inject(design())
        src = once(src, integrated.HARNESS.read_text(), integrated.HARNESS.read_text() + reference)
        if name == "fault":
            src = once(src, "drive <= 0;", "drive <= 7'b1;")
        (folder / "design.sv").write_text(src)
        script = once(integrated.SETUP, "count 6 t:$assert", "count 7 t:$assert")
        script += integrated.BREAK if name == "fault" else integrated.PROVE
        with (folder / "proof.log").open("w") as out:
            subprocess.run(["yosys", "-Q", "-T", "-p", script], cwd=folder, stdout=out,
                           stderr=subprocess.STDOUT, check=True, timeout=300)
        text = (folder / "proof.log").read_text()
        if name == "fault":
            require("SAT proof finished - model found: FAIL!" in text, "mutant escaped")
        else:
            require("Base case for induction length" in text and "Induction step proven: SUCCESS!" in text,
                    "integrated induction incomplete")
    result = dict(assertions=7, scope=integrated.SCOPE, induction=True, clear_fault_rejected=True,
                  rtl_sha256=sha256(design().encode()).hexdigest(), harness_sha256=digest(integrated.HARNESS),
                  solver=subprocess.check_output(["yosys", "-V"], text=True).strip())
    save(WORK / "proof.json", result)
    print(result)


def direct_outputs(module):
    pins = {}
    for bus in ("uio_out", "uio_oe"):
        ports = dict(module["ports"], uio_out=module["ports"][bus])
        pins[bus] = registered.direct_q(dict(module, ports=ports))
    require(len(set(pins["uio_out"] + pins["uio_oe"])) == 14, "shared output flops")
    return pins


def mapping():
    WORK.mkdir(exist_ok=True, parents=True)
    (WORK / "project.sv").write_text(design())
    (WORK / "cells.lib").write_bytes(phy.LIB.read_bytes())
    (WORK / "abc.constr").write_text("set_driving_cell sg13cmos5l_buf_1\nset_load 10\n")
    (WORK / "map.ys").write_text(phy.SCRIPT + "write_json net.json\n")
    with (WORK / "map.log").open("w") as stream:
        subprocess.run(["yosys", "-s", "map.ys"], cwd=WORK, stdout=stream,
                       stderr=subprocess.STDOUT, check=True, timeout=300)
    direct = direct_outputs(read(WORK / "net.json")["modules"][phy.TOP])
    dest = WORK / "timing"
    (dest / NAME).mkdir(exist_ok=True, parents=True)
    for n in ("sta.sh", "timing.py", "mapped.tcl", "pin_windows.py"):
        shutil.copyfile(ROOT / "physical" / n, dest / n)
    shutil.copyfile(WORK / "mapped.v", dest / NAME / "mapped.v")
    save(dest / "maps.json", {NAME: digest(WORK / "mapped.v")})
    print(direct, phy.area(read(WORK / "stats.json")["design"], 3))


def gate_handoffs(net):
    """Sample both forced releases and undriven starts through the selected gates."""
    from physical import startup, release
    dest = WORK / "handoffs"
    dest.mkdir(exist_ok=True, parents=True)
    stream = bytearray()
    checkpoints = []
    for group, source in (("startup", startup), ("release", release)):
        data, cases = source.vectors()
        for c in cases:
            checkpoints.append((group, c, len(stream)//3 + c["edge"]))
        stream.extend(data)
    original = (ROOT / "tests/gatecheck.sv").read_text()
    (dest / "handoff.sv").write_text(once(original, "data & enable,enable,host", "data,enable,host"))
    with (dest / "input").open("w") as out:
        for ui, uio, ctl in zip(stream[::3], stream[1::3], stream[2::3]):
            out.write(f"{ctl:02x}{uio:02x}{ui:02x}\n")
    subprocess.run(["iverilog", "-g2012", "-s", "gatecheck", "-o", "handoff", "handoff.sv",
                    *release.CELLS, RAM, net], cwd=dest, check=True)
    subprocess.run(["vvp", "handoff"], cwd=dest, check=True, timeout=300)
    lines = (dest / "out").read_text().splitlines()
    require(len(lines)*3 == len(stream), "truncated gate handoffs")
    for group, c, t in checkpoints:
        before, after = [line.split() for line in lines[t:t+2]]
        mask = (1 << c["pin"]) if group == "release" else 0
        require(int(before[1], 2) == mask and int(after[1], 2) == 0, "gate OE handoff")
        if mask:
            require(all(int(r[0], 2) & mask == c["bit"]*mask for r in (before, after)), "gate data release")
    result = dict(cases=len(checkpoints), clocks=len(lines), netlist_sha256=digest(net),
                  stimulus_sha256=sha256(stream).hexdigest())
    save(WORK / "gate-handoffs.json", result)
    print(result, flush=True)


def replay(buffered):
    if buffered:
        net = WORK / "sweep" / read(WORK / "sweep.json")["selected"] / "mapped.v"
        level = "zero-delay buffered data and enable, behavioral SRAM"
        gate_handoffs(net)
    else:
        net = WORK / "mapped.v"
        level = "zero-delay registered data and enable, behavioral SRAM"
    result = gate_matrix.replay(net, level)
    save(WORK / ("buffered-gates.json" if buffered else "gates.json"), result)
    print(result)


def sources():
    paths = [Path(__file__).resolve(), BANK, ROOT / "experiments/io_sweep.py",
             Path(registered.__file__).resolve(), registered.BANK, Path(integrated.__file__).resolve(),
             integrated.HARNESS, ROOT / "v2/io_regression.py", ROOT / "v2/tool.py",
             ROOT / "v2/sim.py", ROOT / "tests/pins.cpp", ROOT / "physical/startup.py",
             ROOT / "physical/release.py", ROOT / "physical/timing.py", ROOT / "physical/sta.sh",
             ROOT / "v2/physical.py"]
    return {**gate_matrix.sources(), **{str(p.relative_to(ROOT)): digest(p) for p in paths}}


def validate(data):
    from experiments import io_sweep
    from physical import startup, release
    from v2 import io_regression as regression
    require(data["sources"] == sources() and data["rtl_sha256"] == sha256(design().encode()).hexdigest()
            and data["routed"] is False and data["library_sha256"] ==
            read(ROOT / "evidence/physical.json")["library_sha256"], "wrong candidate inputs")
    proof_data = data["proof"]
    require(proof_data["rtl_sha256"] == data["rtl_sha256"] and proof_data["scope"] == integrated.SCOPE
            and proof_data["assertions"] == 7 and proof_data["induction"] is True
            and proof_data["clear_fault_rejected"] is True
            and proof_data["harness_sha256"] == digest(integrated.HARNESS), "missing integrated proof")
    direct = data["direct_q"]
    require(set(direct) == {"uio_oe", "uio_out"} and all(len(p) == 7 for p in direct.values())
            and len(set(direct["uio_oe"]+direct["uio_out"])) == 14
            and data["area"]["flops"] == 3089 and data["area"]["macros"] == 3, "wrong output structure")
    sweep = data["sweep"]
    io_sweep.audit(sweep)
    require(sweep["netlist_sha256"] == data["netlist_sha256"], "unrelated sweep")
    chosen = sweep["connectivity"][sweep["selected"]]["repaired_sha256"]
    ref = read(ROOT / "evidence/route.json")["repaired"]["gates"]
    for name, net in (("gates", data["netlist_sha256"]), ("buffered_gates", chosen)):
        replay_data = data[name]
        require(net == replay_data["netlist_sha256"] and
                all(replay_data[k] == ref[k] for k in ("frames", "clocks", "stimulus_sha256")),
                "mixed or incomplete protocol replay")
    start, stop = startup.vectors()[0], release.vectors()[0]
    require(data["gate_handoffs"] == dict(cases=224, clocks=34216, netlist_sha256=chosen,
            stimulus_sha256=sha256(start + stop).hexdigest()), "wrong gate handoff experiment")
    suite = data["regressions"]
    for key, raw in (("startup", start), ("release", stop)):
        require(suite["handoffs"][key] == dict(cases=112, clocks=len(raw)//3,
                stimulus_sha256=sha256(raw).hexdigest()), "missing handoff coverage")
    b = suite["boundaries"]
    require((b["accepted"], b["rejected"], b["frames"], b["detected_missing"], b["clocks"])
            == (1760, 1824, 7040, 96, 1260864), "incomplete peer timing sweep")
    require([r["mode"] for r in suite["reloads"]] == list(regression.RESTARTS)
            and all(r["cuts"] == 87 and r["frames"] == 348 for r in suite["reloads"]), "image restart sweep")
    require(len(suite["interrupts"]) == 6 and {(r["mode"], r["filtered"]) for r in suite["interrupts"]}
            == {(m, f) for m in ("stop", "reset", "disable") for f in (False, True)}
            and all(r["interrupts"] == 216 and r["driven"] > 0 and r["pending"] > 0
                    for r in suite["interrupts"]), "live interrupt sweep")


def collect():
    require((WORK / "project.sv").read_text() == design(), "stale registered output RTL")
    netlist = WORK / "mapped.v"
    sweep = read(WORK / "sweep.json")
    selected = WORK / "sweep" / sweep["selected"] / "mapped.v"
    require(digest(selected) == sweep["connectivity"][sweep["selected"]]["repaired_sha256"],
            "wrong buffered gate file")
    out = dict(sources=sources(), proof=read(WORK / "proof.json"), routed=False,
               library_sha256=digest(WORK / "cells.lib"), netlist_sha256=digest(netlist),
               rtl_sha256=digest(WORK / "project.sv"),
               direct_q=direct_outputs(read(WORK / "net.json")["modules"][phy.TOP]),
               area=phy.area(read(WORK / "stats.json")["design"], 3),
               gates=read(WORK / "gates.json"), buffered_gates=read(WORK / "buffered-gates.json"),
               gate_handoffs=read(WORK / "gate-handoffs.json"),
               regressions=read(WORK / "regressions.json"), sweep=sweep)
    validate(out)
    save(WORK / "registered-oe.json", out)


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("stage", choices=("proof", "map", "gates", "buffered-gates", "collect"))
    stage = ap.parse_args().stage
    if stage == "proof":
        proof()
    elif stage == "map":
        mapping()
    elif stage == "collect":
        collect()
    else:
        replay(stage == "buffered-gates")
