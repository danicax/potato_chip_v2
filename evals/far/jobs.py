"""The three main jobs with late signals, see far.py: python3 evals/far/jobs.py [--most 4] [--jobs 4]

The programs and judges of `chip/tests/test_cosim.py` at two speeds: every UART and USB conversation, and 94 of the I2C ones with every kind of interruption (evals/far/sample.py, I-065). The judge sits at the wire, so it also counts the way there and back as part of the answer time.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arch.firmware import i2c, uart, usb
from arch.lanes import Lanes
from evals.far.way import VERDICTS, Way
from evals.far.sample import sample
from evals.threeway import capture, cases, judge

JOBS = [("i2c", 150), ("i2c", 22), ("uart", 521), ("uart", 56), ("usb", 40), ("usb", 14)]       # with the clocks of one bit, as in test_cosim
PROGRAMS = {"i2c": i2c.lanes, "uart": uart.lanes, "usb": usb.lanes}


class Far(Way, Lanes):
    pass


def one(job):
    """(clocks of the slowest answer or None, what is wrong or None)"""
    name, speed, n, late = job
    case = sample(name, speed)[n]
    chip = Far(tuple(case.wires), most=4, together=True)
    chip.late = late
    try:
        return judge(case, capture(case, chip, PROGRAMS[name](speed)), chip.host), None
    except VERDICTS as e:
        return None, f"{type(e).__name__}: {e}"


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--most", type=int, default=4)
    a.add_argument("--jobs", type=int, default=4)
    a.add_argument("--only", help="one job, for example i2c")
    a = a.parse_args()
    with ProcessPoolExecutor(a.jobs) as pool:
        for name, speed in [j for j in JOBS if a.only in (None, j[0])]:
            number = len(sample(name, speed))
            for late in [(0, 0), (0, 0, True)] + [way for n in range(1, a.most + 1) for way in ((n, 0), (0, n), (n, n), (n, n, True))]:
                found = list(pool.map(one, [(name, speed, n, late) for n in range(number)], chunksize=2))
                bad = [w for _, w in found if w]
                slowest = max((s for s, _ in found if s is not None), default="-")
                print(f"{name:4} {speed:3} clocks per bit, out {late[0]} in {late[1]}{' uneven' * (len(late) > 2)}: {number - len(bad)} of {number}, slowest answer {slowest} clocks"
                      + (f"   {Counter(w[:60] for w in bad).most_common(1)}" if bad else ""), flush=True)


if __name__ == "__main__":
    main()
