"""Uneven delay draws at random which clock each edge comes in on, from one fixed seed. What do other draws give? python3 -B evals/far/draws.py

Model, the I2C program in use, at 150 and 120 clocks per bit, a few minutes. First the two conversations that hold SCL for exactly the watchdog's
2,047 clocks, 40 draws each. Then the whole sample of evals/far/sample.py at 150, 5 draws each. Only the way to the chip is drawn again (Way.redraw):
the conversations stay as they are. The first version changed Python's generator for everything, and so also what the partner sent (found by Codex
Desktop, M-0511). Its check with its own fixed traffic is review/assurance/frozen_draws.py. Saved output: draws.txt

Last UART and USB, every conversation, 20 draws each (6 for UART at 521 clocks per bit), with the pins idle until the first level arrives. Next to the
chip, the judge's own decoder (evals/threeway, Reference) listens behind the same way. If both tell the host the same, a wrong answer comes from what
arrived, not from the chip.
"""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals.far import jobs
from evals.far.sample import sample
from evals.far.way import Way
from evals.threeway import capture, cases, judge, uart, usb

HOLDS = "long-high", "long-low"


@lru_cache(None)
def named(speed):
    return {c.name: c for c in cases("i2c", speed, 91, 4)}


def one(work):
    """the rule that failed, or pass"""
    speed, name, draw, late = work
    case = named(speed)[name]
    chip = jobs.Far(tuple(case.wires), most=4, together=True)
    chip.late, chip.redraw = late, draw
    try:
        judge(case, capture(case, chip, jobs.PROGRAMS["i2c"](speed)), chip.host)
    except jobs.VERDICTS as e:
        return getattr(e, "rule", type(e).__name__)
    return "pass"


class FarUart(Way, uart.Reference):
    pass


class FarUsb(Way, usb.Reference):
    pass


DECODERS = {"uart": FarUart, "usb": FarUsb}


@lru_cache(None)
def taken(name, speed):
    return sample(name, speed)


def listen(work, program=None):
    """(conversation, what the judge says of the chip, what it says of its own decoder behind the same way, whether both told the host the same)"""
    name, speed, n, draw, late = work
    case = taken(name, speed)[n]
    verdicts, told = [], []
    for backend, code in ((jobs.Far(tuple(case.wires), most=4, together=True), (program or jobs.PROGRAMS[name])(speed)), (DECODERS[name](speed), None)):
        backend.late, backend.redraw, backend.calm = late, draw, True
        try:
            judge(case, capture(case, backend, code), backend.host)
            verdicts.append("pass")
        except jobs.VERDICTS as e:
            verdicts.append(getattr(e, "rule", type(e).__name__))
        told.append([record[1:] for record in backend.host])
    return case.name, verdicts[0], verdicts[1], told[0] == told[1]


if __name__ == "__main__":
    with ProcessPoolExecutor(3) as pool:
        for speed in (150, 120):
            for late in ((1, 1, True), (2, 2, True)):
                for name in HOLDS:
                    found = Counter(pool.map(one, [(speed, name, draw, late) for draw in range(40)]))
                    print(f"{speed} clocks per bit, {late[0]} each way uneven, {name}: {40 - found['pass']} of 40 draws fail", dict(found), flush=True)
        names = [c.name for c in sample("i2c", 150)]
        for late in ((1, 1, True), (2, 2, True)):
            work = [(150, name, draw, late) for name in names for draw in range(5)]
            bad = Counter((w[1], rule) for w, rule in zip(work, pool.map(one, work, chunksize=4)) if rule != "pass")
            print(f"150 clocks per bit, {late[0]} each way uneven, {len(names)} conversations with 5 draws each: {sum(bad.values())} of {len(work)} fail", dict(bad), flush=True)
        for name, speed, draws in (("uart", 56, 20), ("uart", 521, 6), ("usb", 40, 20), ("usb", 14, 20)):
            for lag in (0, 1, 2):
                work = [(name, speed, n, draw, (lag, lag, True)) for n in range(len(taken(name, speed))) for draw in range(draws)]
                found = list(pool.map(listen, work, chunksize=8))
                bad = Counter(f[0] for f in found if f[1] != "pass")
                print(f"{name} at {speed} clocks per bit, {lag} each way uneven, {len(taken(name, speed))} conversations with {draws} draws each: the chip fails {sum(bad.values())} of {len(work)},",
                      f"the judge's decoder behind the same way {sum(f[2] != 'pass' for f in found)}, and both tell the host the same in {sum(f[3] for f in found)}", dict(bad), flush=True)
