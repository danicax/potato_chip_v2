"""Compare two complete runs. Missing coverage, changed inputs or lost passes fail."""
import argparse
from collections import Counter
import json
from pathlib import Path

from . import cases
from .contract import HZ
from .controls import calibrate
from .run import fingerprint, summarize


def verified(report, pool):
    if report["hz"] != HZ or report["workload"] != fingerprint(pool):
        raise ValueError("different clock, stimulus, program profile or expected result")
    cases_by_name = {c.name: c for c in pool}
    entries = report["cases"]
    if len(entries) != len(pool) or {e["case"] for e in entries} != set(cases_by_name):
        raise ValueError("missing, duplicate or incomplete case set")
    for e in entries:
        case = cases_by_name[e["case"]]
        if (case.profile, case.clocks, case.family, calibrate(case)) != (
                e["profile"], e["clocks"], e["family"], e["controls"]):
            raise ValueError(f"changed workload or controls for {case.name}")
        status = e["status"]
        if status == "pass":
            if type(e.get("margin")) is not int or e["margin"] < 0 or "rule" in e:
                raise ValueError(f"invalid pass for {case.name}")
        elif status == "fail":
            if not e.get("rule") or not e.get("detail"):
                raise ValueError(f"missing failure for {case.name}")
        elif status != "not run":
            raise ValueError(f"unknown status for {case.name}")
    if report["rows"] != summarize(entries, report["design"], report["level"]):
        raise ValueError("summary disagrees with individual results")
    return {e["case"]: e["status"] for e in entries}


def compare(before, after, pool):
    old, new = (verified(r, pool) for r in (before, after))
    if before["level"] != after["level"]:
        raise ValueError("cannot compare evidence from different simulation levels")
    regressions, improvements, exposed = [], [], []
    for name in sorted(old):
        if old[name] == new[name]:
            continue
        if new[name] == "not run" or old[name] == "pass":
            regressions.append(name)
        elif new[name] == "pass":
            improvements.append(name)
        else:
            exposed.append(name)
    return regressions, improvements, exposed


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    args = p.parse_args()
    reports = [json.loads(f.read_text()) for f in (args.before, args.after)]
    lost, gained, exposed = compare(*reports, list(cases()))
    for report in reports:
        print(report["design"], report["level"], dict(Counter(e["status"] for e in report["cases"])))
    for label, names in (("Regressions", lost), ("New passes", gained), ("Newly exercised failures", exposed)):
        print(label, len(names), *names)
    return int(bool(lost))


if __name__ == "__main__":
    raise SystemExit(main())
