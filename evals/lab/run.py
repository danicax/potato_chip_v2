"""Run pin workloads and keep unsupported profiles visible. See README.md."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path
import subprocess
import tempfile

from evals.judges import Violation
from . import cases
from .contract import HZ, judge
from .controls import calibrate

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BOARD = ROOT / "results/lab.json"


def fingerprint(pool):
    data = json.dumps([asdict(c) for c in pool], sort_keys=True, separators=(",", ":"))
    return sha256(data.encode()).hexdigest()


def measure(work):
    case, module, rtl = work
    backend = import_module(module)
    entry = dict(case=case.name, family=case.family, clocks=case.clocks, profile=case.profile,
                 status="not run", controls=calibrate(case))
    code = backend.program(case.profile)
    if code is None:
        return entry
    trace = backend.capture(case.stimulus(), code, rtl=rtl)
    try:
        margin = judge(case, trace)
    except Violation as exc:
        entry.update(status="fail", rule=exc.rule, detail=str(exc))
    else:
        entry.update(status="pass", margin=margin)
    return entry


def summarize(entries, design, level):
    rows = []
    for family in sorted({e["family"] for e in entries}):
        part = [e for e in entries if e["family"] == family]
        counts = Counter(e["status"] for e in part)
        failed = next((e for e in part if e["status"] == "fail"), None)
        margins = [e["margin"] for e in part if e.get("margin") is not None]
        note = f'{sum(e["controls"] for e in part)} damaged traces rejected.'
        if failed:
            note += f' First failure {failed["case"]} ({failed["detail"]}).'
        if counts["not run"]:
            note += f' {counts["not run"]} waiting for firmware.'
        if margins:
            note += f' Smallest passing deadline margin {min(margins)} clocks.'
        rows.append(dict(eval=family, design=design, level=level if counts["not run"] < len(part) else "controls only",
                         value=f'{counts["pass"]} / {len(part)}' if counts["not run"] < len(part) else f"{len(part)} pending", target="all cases",
                         status="fail" if failed else "not run" if counts["not run"] else "pass", note=note))
    return rows


def save(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    Path(f.name).replace(path)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rtl", action="store_true")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--backend", default="evals.lab.s13")
    p.add_argument("--output", type=Path)
    p.add_argument("--strict", action="store_true", help="require every profile and every case")
    p.add_argument("--case", help="one exact case name")
    args = p.parse_args()
    pool = [c for c in cases() if args.case is None or c.name == args.case]
    if not pool or len({c.name for c in pool}) != len(pool):
        p.error("no match or duplicate workload name")
    if args.jobs < 1:
        p.error("need at least one worker")
    default = args.backend == "evals.lab.s13" and args.case is None
    path = args.output or (DEFAULT_BOARD if default else ROOT / "build/lab/result.json")
    if not default and path.resolve() == DEFAULT_BOARD.resolve():
        p.error("use a separate output for trials or subsets")
    design = "S13" if args.backend == "evals.lab.s13" else args.backend
    level = "RTL replay" if args.rtl else "model"
    def report(rows, entries):
        save(path, dict(generated=datetime.now(timezone.utc).isoformat(), hz=HZ, revision=rev, dirty=dirty,
                        workload=fingerprint(pool), design=design, level=level, rows=rows, cases=entries))
    def git(*cmd):
        return subprocess.check_output(["git", *cmd], cwd=ROOT, text=True).strip()
    rev = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain", "--", "evals", "chip", "arch"))
    report([dict(eval="Application suite", design=design, level=level, status="not run",
                 value="—", target="complete run", note="Incomplete. A new run replaces these scores only after all jobs finish.")], [])
    work = [(c, args.backend, args.rtl) for c in pool]
    if args.jobs == 1:
        results = list(map(measure, work))
    else:
        with ProcessPoolExecutor(args.jobs) as workers:
            results = list(workers.map(measure, work))
    rows = summarize(results, design, level)
    report(rows, results)
    for r in rows:
        print(r["eval"], r["status"], r["value"], r["note"])
    print(path)
    return int(args.strict and any(r["status"] != "pass" for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
