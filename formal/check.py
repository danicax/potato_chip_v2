"""Run and calibrate bounded Yosys SAT checks on the V2 reaction unit."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "v2/rtl/reaction.sv"
HARNESS = ROOT / "formal/reaction.sv"
WORK = ROOT / "build/formal"

# A unique, deliberate DUT mutation must produce a concrete counterexample
# under the same harness, parameters and depth as each clean proof.
CHECKS = {
    "ownership": (12, "assign owned = active ?", "assign owned = !active ?"),
    "echo": (36, "^ action[7:0];", "^ action[7:0] ^ 8'h01;"),
    "cancel": (15, "selected && !discard && !idle_limit", "selected && !idle_limit"),
    "mirror": (62, "bytes[{~addr[2:0],store_high}]", "bytes[{~addr[2:0],~store_high}]"),
    "preload": (12, "TABLE && &initialized", "TABLE && |initialized"),
    "filter_single": (22, "if (sample == raw) stable <= raw;", "stable <= raw;"),
    "timeout_guard": (14, "age == timeout - 1'b1", "age == timeout"),
}


def mutate(text, before, after):
    if text.count(before) != 1:
        raise ValueError(f"mutation site changed: {before}")
    return text.replace(before, after)


def prove(top, depth, source, broken):
    stem = top + ("-mutant" if broken else "-clean")
    path = WORK / (stem + ".sv")
    path.write_text(source)
    command = (f"read_verilog -formal -sv {path.name} harness.sv; "
               f"prep -flatten -top {top}; chformal -lower; memory_map; opt_clean; "
               "select -assert-any t:$assert; "
               f"sat -seq {depth} -prove-asserts -timeout 90 -show-ports "
               f"-dump_vcd {stem}.vcd " + ("-falsify" if broken else "-verify"))
    log = WORK / (stem + ".log")
    with log.open("w") as stream:
        p = subprocess.run(["yosys", "-Q", "-T", "-p", command], cwd=WORK,
                           stdout=stream, stderr=subprocess.STDOUT, timeout=150)
    result = log.read_text()
    expected = ("SAT proof finished - model found: FAIL!" if broken else
                "SAT proof finished - no model found: SUCCESS!")
    if p.returncode or result.count(expected) != 1:
        raise RuntimeError(f"unexpected proof result in {log}\n{result[-900:]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=WORK / "report.json")
    args = parser.parse_args()
    WORK.mkdir(exist_ok=True, parents=True)
    rtl, harness = RTL.read_bytes(), HARNESS.read_bytes()
    (WORK / "harness.sv").write_bytes(harness)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text('{"complete":false}\n')
    checks = {}
    for top, (depth, before, after) in CHECKS.items():
        mutant = mutate(rtl.decode(), before, after)
        prove(top, depth, mutant, True)
        prove(top, depth, rtl.decode(), False)
        checks[top] = dict(depth=depth, bounded=True, mutation_rejected=True,
                           mutation=[before, after])
        print(f"{top}: {depth} steps, control rejected, clean proof passed", flush=True)
    if RTL.read_bytes() != rtl or HARNESS.read_bytes() != harness:
        raise RuntimeError("inputs changed during checks")
    result = dict(complete=True, level="bounded SAT, extended reaction unit only",
                  variant=3, solver=subprocess.check_output(["yosys", "-V"], text=True).strip(),
                  rtl_sha256=sha256(rtl).hexdigest(), harness_sha256=sha256(harness).hexdigest(),
                  script_sha256=sha256(Path(__file__).read_bytes()).hexdigest(), checks=checks)
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
