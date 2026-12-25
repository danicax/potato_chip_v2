"""One wire later than the others, for the three jobs and the 30 practice protocols: python3 -B evals/far/skew.py

Each wire in turn (p0 to p6 for the practice protocols, the job's own wires for the jobs) is 1 or 2 clocks later than the rest, on top of no delay and one clock each way. Prints what fails, and for the jobs also how many
conversations the chip drove that wire in at all: a later wire that the chip only listens on tests nothing (I-064). Caveat 36.
"""
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals.far import jobs, unknown
from evals.far.sample import sample
from evals.threeway import cases
from chip.tests import test_practice as practice
from evals.aliens import cases as acases
from evals.far.way import VERDICTS
PINS = [f"p{i}" for i in range(7)]


def job(work):
    """(what is wrong or None, whether the chip drove the later wire), like jobs.one"""
    name, speed, n, late = work
    case = sample(name, speed)[n]
    chip = jobs.Far(tuple(case.wires), most=4, together=True)
    chip.late = late
    try:
        jobs.judge(case, jobs.capture(case, chip, jobs.PROGRAMS[name](speed)), chip.host)
        what = None
    except VERDICTS as e:
        what = f"{type(e).__name__}: {e}"
    return what, late[3][0] in chip.used

WAYS = [(o, i, False, (p, m)) for (o, i) in ((0, 0), (1, 1)) for m in (1, 2) for p in PINS]
if __name__ == "__main__":
    only = sys.argv[1:]                    # jobs: only the three jobs
    with ProcessPoolExecutor(3) as pool:
        for name, speed in jobs.JOBS:
            number = len(sample(name, speed))
            wires = list(list(cases(name, speed, 91, 4))[0].wires)
            for late in [(o, i, False, (p, m)) for (o, i) in ((0, 0), (1, 1)) for m in (1, 2) for p in wires]:
                found = list(pool.map(job, [(name, speed, n, late) for n in range(number)], chunksize=2))
                bad = [w for w, _ in found if w]
                print("JOB", name, speed, late, f"driven in {sum(d for _, d in found)} of {number}, {len(bad)} bad", Counter(w[:60] for w in bad).most_common(1) if bad else "", flush=True)
            print("job done", name, speed, flush=True)
        for late in WAYS * (not only):
            js = [(nm, n, late) for nm in practice.SHEETS for n in range(len(list(acases(practice.sheet(nm)))))]
            bad = Counter(nm for (nm, _, _), w in zip(js, pool.map(unknown.one, js, chunksize=4)) if w)
            print("PRACTICE", late, len(practice.SHEETS) - len(bad), "of", len(practice.SHEETS), dict(bad), flush=True)
