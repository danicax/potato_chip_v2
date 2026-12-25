"""Short spikes on the wires that the chip listens to, for the three jobs: python3 -B evals/far/spikes.py [--jobs 3]

Noise and crosstalk put short pulses on a wire. Only the chip sees them here: the partner and the judge see the clean wire, so the right answer stays the same.
The I2C standard asks a fast-mode receiver to ignore spikes up to 50 ns, three clocks of this 60 MHz harness (tSP). UART and USB ask nothing of the kind;
a spike there is reported for information. Every ninth conversation, as in jobs.py, gets one spike of 1, 2 or 3 clocks on one wire, at positions drawn with a fixed seed.
A spike is "alone" when the clean wire keeps one level from the clock before it to the clock after it; otherwise it touches a real edge, which moves or splits that edge.
Codex Desktop asked for the two to be counted apart (M-0422). A spike must flip as many clocks as it says, or the test stops.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arch.lanes import Lanes
from evals.far import jobs
from evals.far.way import VERDICTS
from evals.threeway import capture, cases, judge


class Spiky(Lanes):
    """What the chip reads on `pin` is the other level for `width` clocks from clock `at`."""
    spike = None, 0, 0
    record = None

    def load(self, program):
        self.now = 0
        self.flipped = 0
        return super().load(program)

    def step(self, clocks):
        if clocks != 1:
            raise ValueError("one clock at a time")
        self.now += 1
        return super().step(1)

    def drive(self, levels):
        pin, at, width = self.spike
        if pin is not None and pin not in levels:
            raise ValueError(f"no pin {pin} here, only {sorted(levels)}")
        if self.record is not None:
            self.record.append(levels[pin] if pin in levels else None)
        if at <= self.now < at + width and levels.get(pin) in ("0", "1"):
            levels = dict(levels, **{pin: "10"[int(levels[pin])]})
            self.flipped += 1
        super().drive(levels)


CLEAN = {}


def clean(name, speed, n, pin):
    """what the chip reads on `pin` in each clock of the clean conversation"""
    if (name, speed, n, pin) not in CLEAN:
        case = list(cases(name, speed, 91, 4))[::9][n]
        chip = Spiky(tuple(case.wires), most=4, together=True)
        chip.spike, chip.record = (pin, 0, 0), []
        capture(case, chip, jobs.PROGRAMS[name](speed))
        CLEAN[name, speed, n, pin] = chip.record
    return CLEAN[name, speed, n, pin]


def one(work):
    """(what is wrong or None, "alone" or "edge"). The spike starts at a fraction `where` of the clean conversation, at least one clock in from either end."""
    name, speed, n, (pin, where, width) = work
    case = list(cases(name, speed, 91, 4))[::9][n]
    before = clean(name, speed, n, pin)
    at = 1 + int(where * (len(before) - width - 2))
    around = set(before[at - 1:at + width + 1])
    kind = "alone" if len(around) == 1 and around <= {"0", "1"} else "edge"
    chip = Spiky(tuple(case.wires), most=4, together=True)
    chip.spike = pin, at, width
    try:
        judge(case, capture(case, chip, jobs.PROGRAMS[name](speed)), chip.host)
        what = None
    except VERDICTS as e:
        what = f"{type(e).__name__}: {e}"
    if kind == "alone" and chip.flipped != width:
        raise RuntimeError(f"spike of {width} flipped {chip.flipped} clocks at {at} in {name} {speed} {n} {pin}")
    return what, kind


def work(name, speed, places=8):
    """Every conversation, every wire, widths 1 to 3, `places` positions each inside the conversation."""
    chance = random.Random(f"{name}{speed}")
    for n, case in enumerate(list(cases(name, speed, 91, 4))[::9]):
        for pin in [w for w in case.wires if w != "end"]:        # `end` asks the UART job for its answer; it belongs to the harness
            for width in (1, 2, 3):
                for _ in range(places):
                    yield name, speed, n, (pin, chance.random(), width)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--jobs", type=int, default=3)
    a.add_argument("--places", type=int, default=8)
    a = a.parse_args()
    with ProcessPoolExecutor(a.jobs) as pool:
        for name, speed in jobs.JOBS:
            todo = list(work(name, speed, a.places))
            found = list(pool.map(one, todo, chunksize=8))
            for pin in dict.fromkeys(w[3][0] for w in todo):
                for width in (1, 2, 3):
                    rows = [(w, f) for w, f in zip(todo, found) if w[3][0] == pin and w[3][2] == width]
                    for kind in ("alone", "edge"):
                        hit = [f for _, f in rows if f[1] == kind]
                        bad = [f[0] for f in hit if f[0]]
                        print(f"{name:4} {speed:3} {pin:3} {width} clocks, {kind:5}: {len(bad)} of {len(hit)} changed the answer"
                              + (f"   {Counter(b[:70] for b in bad).most_common(2)}" if bad else ""), flush=True)


if __name__ == "__main__":
    main()
