"""Recheck the conflicting alarm profiles without changing any existing evidence.

Only the seven foreign-address tests change their initial alarm configuration.
The original inputs, output requirements and judge are exactly the same.
"""
import argparse
from copy import copy
import json

from . import cases
from .contract import HZ
from .run import fingerprint, measure, summarize

BACKEND = "evals.lab.parallel"


def explicit_flags():
    original = [c for c in cases() if c.family == "sensor" and c.name.startswith("foreign-")]
    if len(original) != 7 or any(c.profile != "sensor/401" for c in original):
        raise ValueError("recheck the original alarm profiles")
    for c in original:
        configured = copy(c)
        configured.profile = "sensor/401/0"
        yield configured


def repeat(rtl):
    pool = list(explicit_flags())
    results = [measure((c, BACKEND, rtl)) for c in pool]
    level = "RTL replay" if rtl else "model"
    return dict(hz=HZ, workload=fingerprint(pool), design=BACKEND, level=level,
                rows=summarize(results, BACKEND, level), cases=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", action="store_true")
    args = parser.parse_args()
    answer = repeat(args.rtl)
    print(json.dumps(answer, indent=2))
    raise SystemExit(int(any(e["status"] != "pass" for e in answer["cases"])))
