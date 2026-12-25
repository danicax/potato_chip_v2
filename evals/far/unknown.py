"""The practice protocols of the generator with late signals, see far.py: python3 evals/far/unknown.py [--most 4]

The same 30 protocols, the same judge and the same program as in chip/tests/test_practice.py. The judge measures at the wire, also how long an answer takes, so a delay eats up the time that the program has for it.
Until 2026-12-17 the program answered in the last moment that the protocol allows, and one clock of delay broke all 30. Now it answers an eighth of the allowed time earlier.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from chip.tests import test_practice as practice
from evals.aliens import cases
from evals.far.way import VERDICTS, Way


class Far(Way, practice.Noisy):
    pass


def one(job):
    """None, or why this conversation fails"""
    name, n, late = job
    p = practice.sheet(name)
    with mock.patch.object(practice, "Noisy", Far), mock.patch.object(Far, "late", late):
        try:
            practice.converse(p, list(cases(p))[n], practice.program(p), False)
        except VERDICTS as e:
            return f"{type(e).__name__}: {e}"
    return None


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("names", nargs="*", default=practice.SHEETS)
    a.add_argument("--most", type=int, default=4)
    a.add_argument("--jobs", type=int, default=4)
    a = a.parse_args()
    with ProcessPoolExecutor(a.jobs) as pool:
        for late in [(0, 0), (0, 0, True)] + [way for n in range(1, a.most + 1) for way in ((n, 0), (0, n), (n, n), (n, n, True))]:
            jobs = [(name, n, late) for name in a.names for n in range(len(list(cases(practice.sheet(name)))))]
            bad = {}
            for (name, n, _), what in zip(jobs, pool.map(one, jobs, chunksize=4)):
                if what:
                    bad.setdefault(name, []).append((n, what))
            print(f"out {late[0]} in {late[1]}{' uneven' * (len(late) > 2)}: {len(a.names) - len(bad)} of {len(a.names)} protocols, {len(jobs) - sum(map(len, bad.values()))} of {len(jobs)} conversations", flush=True)
            for name, found in bad.items():
                print(f"    {name}: {len(found)} bad, {Counter(w[:70] for _, w in found).most_common(2)}", flush=True)


if __name__ == "__main__":
    main()
