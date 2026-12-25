"""Prove six clocked invariants inside both complete three-group wrappers.

Leave every SRAM read value free. This makes no assumptions about the
program, memory latency or the correctness of the SRAMS. The SAT model has
one synchronous clock and requires reset on its first edge.
"""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from experiments import registered
from v2.physical import ROOT, digest, fixed_rtl, once, CELL

HARNESS = ROOT / "formal/integrated.svh"
WORK = ROOT / "build/integrated"
SETUP = ("read_verilog -formal -sv design.sv; prep -top tt_um_lanes -flatten; "
         f"select -assert-count 3 t:{CELL}; cutpoint -blackbox; chformal -lower; memory_map; opt_clean; "
         "select -assert-count 6 t:$assert; select -assert-count 1 t:$assume; "
         "sat -set-assumes -prove-asserts -timeout 150 ")
PROVE = "-tempinduct -seq 2 -maxsteps 6 -verify"
BREAK = "-seq 3 -falsify -dump_vcd fault.vcd"
SCOPE = "Single clock, first edge reset, three arbitrary SRAM read ports"


def designs():
    return {"routed_rtl": fixed_rtl("extended", 3), "registered_rtl": registered.design()}


def inject(design):
    source, end = design.rsplit("endmodule", 1)
    if "module tt_um_lanes" not in source or "endmodule" in source.split("module tt_um_lanes")[1]:
        raise ValueError("top must be the last module")
    return source + HARNESS.read_text() + "endmodule" + end


def check_run(name, rtl, broken):
    folder = WORK / name / ("fault" if broken else "clean")
    folder.mkdir(exist_ok=True, parents=True)
    if broken:
        rtl = once(rtl, "assign uio_oe = {1'b0,", "assign uio_oe = {1'b1,")
    (folder / "design.sv").write_text(inject(rtl))
    cmd = SETUP + (BREAK if broken else PROVE)
    log = folder / "sat.log"
    with log.open("w") as stream:
        p = subprocess.run(["yosys", "-Q", "-T", "-p", cmd], cwd=folder, timeout=300,
                           stdout=stream, stderr=subprocess.STDOUT)
    text = log.read_text()
    if broken:
        ok = text.count("SAT proof finished - model found: FAIL!") == 1
    else:
        ok = ("Base case for induction length" in text and
              text.count("Induction step proven: SUCCESS!") == 1)
    if p.returncode or not ok:
        raise RuntimeError(f"Unexpected result for {name} in {log}\n{text[-800:]}")
    if not broken:
        return int(re.findall(r"Base case for induction length (\d+) proven\.", text)[-1])


def validate(report):
    expected = designs()
    if (report["script_sha256"] != digest(Path(__file__)) or report["harness_sha256"] != digest(HARNESS)
            or report["scope"] != SCOPE or report["assertions"] != 6 or set(report["runs"]) != set(expected)):
        raise ValueError("integrated proof changed or incomplete")
    for name, rtl in expected.items():
        row = report["runs"][name]
        if (row["rtl_sha256"] != sha256(rtl.encode()).hexdigest() or not 1 <= row["induction_length"] <= 6
                or row["induction_proved"] is not True or row["stuck_enable_rejected"] is not True):
            raise ValueError(f"unverified integrated proof for {name}")


def main():
    WORK.mkdir(exist_ok=True, parents=True)
    output = WORK / "integrated.json"
    output.write_text('{"complete":false}\n')
    runs = {}
    for name, rtl in designs().items():
        check_run(name, rtl, True)
        length = check_run(name, rtl, False)
        runs[name] = dict(rtl_sha256=sha256(rtl.encode()).hexdigest(), induction_length=length,
                          induction_proved=True, stuck_enable_rejected=True)
        print(name, "stuck enable rejected, induction passed", flush=True)
    report = dict(script_sha256=digest(Path(__file__)), harness_sha256=digest(HARNESS),
                  solver=subprocess.check_output(["yosys", "-V"], text=True).strip(), scope=SCOPE,
                  assertions=6, runs=runs)
    validate(report)
    output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
