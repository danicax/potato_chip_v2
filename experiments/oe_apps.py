"""Replay the frozen applications on the G3 candidate with registered pin enables."""
from argparse import ArgumentParser
from hashlib import sha256
import subprocess

from experiments import registered_oe as oe
from v2 import lab_backend as backend, qualify as lab

WORK = oe.WORK / "applications"
REPORT = WORK / "oe-applications.json"


def inputs():
    return dict(rtl_sha256=sha256(oe.design().encode()).hexdigest(),
                runner_sha256=oe.digest(oe.ROOT / "experiments/oe_apps.py"),
                sram_sha256=oe.digest(backend.SRAM), model=lab.model_inputs(),
                frozen_sha256=lab.FROZEN, hz=lab.HZ)


def compile_candidate():
    (WORK / "project.sv").write_text(oe.design())
    (WORK / "top.sv").write_text(backend.TOP)
    (WORK / "check.cpp").write_text(backend.DRIVER)
    with (WORK / "build.log").open("w") as log:
        subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "2", "-DSIM",
                        "-Wno-fatal", "--top-module", "qualification", "-GGROUPS=3",
                        "top.sv", "project.sv", backend.SRAM, "check.cpp"], cwd=WORK,
                       stdout=log, stderr=subprocess.STDOUT, check=True, timeout=240)
    return WORK / "obj_dir/Vqualification"


def validate(data):
    ref = oe.read(oe.ROOT / "evidence/qualification.json")
    expected = next(r for r in ref["groups"] if r["groups"] == 3)
    oe.require(data["inputs"] == inputs() and data["complete"] is True
               and data["vectors_sha256"] == ref["vectors_sha256"]
               and data["inputs"]["model"] == ref["model"], "stale application replay")
    oe.require(data["result"] == expected and expected["eligible"]
               and not expected["mismatches"] and expected["checked_clocks"] == 9159641
               and expected["checked_reads"] == 2234284
               and expected["counts"] == {"required": {"pass": 209}, "optional": {"pass": 104},
                                          "explicit": {"pass": 7}, "ambiguous": {"fail": 7}},
               "registered outputs changed the application results")


def run(jobs, reuse):
    WORK.mkdir(exist_ok=True, parents=True)
    oe.save(REPORT, dict(complete=False))
    before = inputs()
    records = lab.prepare(lab.workloads(), jobs, reuse)
    vectors = sha256("".join(r["vector_sha256"] for r in records).encode()).hexdigest()
    ref = oe.read(oe.ROOT / "evidence/qualification.json")
    oe.require(vectors == ref["vectors_sha256"], "wrong application inputs")
    oe.require([{k: r[k] for k in ref["cases"][i]} for i, r in enumerate(records)] == ref["cases"]
               and all(("rule" in r) == ("rule" in c) for r, c in zip(records, ref["cases"])),
               "changed reference verdicts")
    exe = compile_candidate()
    controls = lab.check_replay(exe, records)
    results = {}
    for i, record in enumerate(records):
        path = backend.WORK / f"{i}.bin"
        buf = path.read_bytes()
        oe.require(sha256(buf).hexdigest() == record["vector_sha256"], "changed stimulus")
        p = subprocess.run([exe], input=buf, capture_output=True, timeout=60)
        expected = f"ok {record['clocks']} {record['reads']}\n".encode()
        oe.require(p.returncode == 0 and p.stdout == expected,
                   f"{record['name']} replay failed: {p.stdout!r} {p.stderr!r}")
        results[i] = None
    result = lab.summarize(records, 3, results)
    result["rejected_controls"] = controls
    data = dict(complete=True, inputs=before, vectors_sha256=vectors, result=result)
    validate(data)
    oe.save(REPORT, data)
    print(result)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--reuse", action="store_true", help="check and reuse make lab vectors")
    args = parser.parse_args()
    run(args.jobs, args.reuse)
