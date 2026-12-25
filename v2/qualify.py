"""Check V2's legacy mode at 48 MHz with the frozen S13 workload.

Run python3 -m v2.qualify to build and simulate all three group counts.
Only three-group coverage gates this sweep. Each candidate also has its own
eligibility flag. Incompatible images count as unsupported, never as passes.
"""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from evals.judges import Violation
from evals.lab import cases
from evals.lab.compare import verified
from evals.lab.contract import HZ, judge
from evals.lab.flags import explicit_flags
from evals.lab.parallel import program
from evals.lab.run import save
from .lab_backend import ROOT, WORK, compile_rtl, digest, encode, sources

FROZEN = {
    "combined": "3fb73539ffee2cb114382e2f82385b0c2d038369411149bf80d4d4b163746b5f",
    "flags": "31966048acab60792e90ca462ebce004e89ff02b90678844d8ca4aa377d8aa59",
}
OPTIONAL = {"concurrent", "seven pins", "bridge"}
TOTALS = {"required": 209, "optional": 104, "ambiguous": 7, "explicit": 7}


def workloads():
    result = []
    for key, pool in (("combined", list(cases())), ("flags", list(explicit_flags()))):
        path = ROOT / f"evals/lab/evidence/{key}.json"
        if digest(path) != FROZEN[key]:
            raise ValueError(f"the frozen {key} report has changed")
        report = json.loads(path.read_text())
        status = verified(report, pool)  # Replays all negative controls too.
        for case in pool:
            if key == "flags":
                tier = "explicit"
            elif case.family in OPTIONAL:
                tier = "optional"
            elif status[case.name] == "pass":
                tier = "required"
            else:
                tier = "ambiguous"
            result.append((tier, case))
    if Counter(t for t, _ in result) != TOTALS:
        raise ValueError("wrong required/optional split")
    return result


def vector(item):
    index, (tier, case) = item
    code = program(case.profile)
    trace, buf, reads, image_bytes = encode(case.stimulus(), code)
    record = dict(tier=tier, name=case.name, family=case.family, groups=len(code),
                  clocks=len(buf) // 8, reads=reads, image_bytes=image_bytes,
                  application_clocks=case.clocks, vector_sha256=sha256(buf).hexdigest())
    try:
        record["margin"] = judge(case, trace)
    except Violation as exc:
        record.update(rule=exc.rule, detail=str(exc))
    (WORK / f"{index}.bin").write_bytes(buf)
    return record


def model_inputs():
    paths = [ROOT / p for p in ("arch/lanes.py", "arch/machine.py", "chip/asm.py", "chip/cosim.py",
                                "v2/lab_backend.py", "v2/qualify.py")]
    for folder in ("arch/firmware", "chip/examples", "evals/lab", "evals/judges", "evals/mystery_uart", "evals/threeway"):
        paths.extend(p for p in (ROOT / folder).rglob("*") if p.suffix in (".txt", ".py"))
    return sha256(json.dumps({str(p.relative_to(ROOT)): digest(p) for p in paths},
                             sort_keys=True).encode()).hexdigest()


def prepare(pool, jobs, reuse):
    WORK.mkdir(parents=True, exist_ok=True)
    manifest = WORK / "vectors.json"
    source = model_inputs()
    if reuse:
        data = json.loads(manifest.read_text())
        if data["model"] != source:
            raise ValueError("reference sources changed, regenerate without --reuse")
        records = data["cases"]
    else:
        with ProcessPoolExecutor(jobs) as workers:
            records = list(workers.map(vector, enumerate(pool)))
    if [(r["tier"], r["name"]) for r in records] != [(t, c.name) for t, c in pool]:
        raise ValueError("wrong vector identities or order")
    for i, record in enumerate(records):
        if digest(WORK / f"{i}.bin") != record["vector_sha256"]:
            raise ValueError(f"stale vectors for {record['name']}")
    if model_inputs() != source:
        raise ValueError("reference changed during encoding")
    if not reuse:
        save(manifest, dict(model=source, cases=records))
    return records


def check_replay(exe, records):
    """Prove the real driver rejects damaged pin, host, status and partial records."""
    pending = {"host": 4, "enable": 5, "drive": 6, "flags": 7, "truncated": -1}
    for i, record in enumerate(records):
        if record["groups"] != 1:
            continue
        buf = (WORK / f"{i}.bin").read_bytes()
        for name, offset in list(pending.items()):
            if name == "host":
                at = next((n for n in range(0, len(buf), 8) if buf[n+3] and buf[n+4]), None)
            elif name == "drive":
                at = next((n for n in range(0, len(buf), 8) if buf[n+5]), None)
            else:
                at = 8 * 3  # First idle cycle with reset released.
            if at is None:
                continue
            if name == "truncated":
                damaged = buf[:-1]
                expected = (2, b"")
            else:
                damaged = bytearray(buf[:at+8])
                mask = buf[at+5] if name == "drive" else 1
                damaged[at+offset] ^= mask & -mask
                expected = (3, f"{name} {at // 8}\n".encode())
            result = subprocess.run([exe], input=damaged, capture_output=True)
            if (result.returncode, result.stdout) != expected:
                raise ValueError(f"replay failed its {name} control: {result}")
            del pending[name]
        if not pending:
            return ["host", "enable", "drive", "flags", "truncated"]
    raise ValueError(f"missing control stimulus for {list(pending)}")


def summarize(records, groups, results):
    """Only a successful full replay and a passing peer verdict earn a pass."""
    counts = {tier: Counter() for tier in TOTALS}
    by_family = {}
    clocks = reads = 0
    problems = []
    expected = {i for i, r in enumerate(records) if r["groups"] <= groups}
    if set(results) != expected:
        raise ValueError("incomplete or unsupported replay set")
    for i, r in enumerate(records):
        if i not in results:
            status = "unsupported"
        elif results[i]:
            status = "mismatch"
            problems.append(dict(tier=r["tier"], name=r["name"], mismatch=results[i]))
        else:
            status = "fail" if "rule" in r else "pass"
            clocks += r["clocks"]
            reads += r["reads"]
        counts[r["tier"]][status] += 1
        if r["tier"] == "required":
            by_family.setdefault(r["family"], Counter())[status] += 1
    if any(sum(counts[tier].values()) != n for tier, n in TOTALS.items()):
        raise ValueError("partial qualification")
    eligible = all(counts[tier]["pass"] == TOTALS[tier] for tier in ("required", "explicit"))
    return dict(groups=groups, eligible=eligible, counts=counts, required_by_family=by_family,
                checked_clocks=clocks, checked_reads=reads, mismatches=problems)


def replay(groups, records, reference=False):
    exe = compile_rtl(groups, reference)
    controls = check_replay(exe, records)
    results = {}
    for i, r in enumerate(records):
        if r["groups"] > groups:
            continue
        with (WORK / f"{i}.bin").open("rb") as stream:
            p = subprocess.run([exe], stdin=stream, capture_output=True, text=True)
        expected = f"ok {r['clocks']} {r['reads']}\n"
        if p.returncode == 3:
            results[i] = p.stdout.strip()
            if not results[i]:
                raise ValueError("missing mismatch location")
        elif p.returncode or p.stdout != expected:
            raise RuntimeError(f"incomplete replay of {r['name']}: {p}")
        else:
            results[i] = None
    row = summarize(records, groups, results)
    row["rejected_controls"] = controls
    return row


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=3, help="parallel peer models")
    parser.add_argument("--reuse", action="store_true", help="reuse hash-checked model vectors")
    parser.add_argument("--reference", action="store_true", help="test the unmodified S13 RTL instead")
    parser.add_argument("--output", type=Path, default=WORK / "report.json")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("need at least one worker")
    if args.reference and args.output.resolve() == ROOT / "evidence/qualification.json":
        parser.error("the published V2 evidence path requires the integrated design")
    source_hashes = lambda: {str(p.relative_to(ROOT)): digest(p) for p in sources(args.reference)}
    inputs = source_hashes()
    save(args.output, dict(complete=False))
    records = prepare(workloads(), args.jobs, args.reuse)
    print(f"Prepared {len(records)} calibrated application traces", flush=True)
    results = []
    for groups in (1, 2, 3):
        row = replay(groups, records, args.reference)
        results.append(row)
        print(f"{groups} groups, eligible={row['eligible']}, {row['counts']}", flush=True)
    if source_hashes() != inputs:
        raise RuntimeError("RTL changed during qualification")
    summary = dict(complete=True, hz=HZ, design="S13" if args.reference else "V2 legacy mode",
                   level="Verilator two-state RTL replay, no annotated delays", rtl=inputs,
                   model=model_inputs(), frozen_sha256=FROZEN, groups=results,
                   cases=[{k: r[k] for k in ("tier", "name", "family", "groups", "margin", "rule", "detail")
                           if k in r} for r in records],
                   vectors_sha256=sha256("".join(r["vector_sha256"] for r in records).encode()).hexdigest())
    save(args.output, summary)
    return int(not results[-1]["eligible"])


if __name__ == "__main__":
    raise SystemExit(main())
