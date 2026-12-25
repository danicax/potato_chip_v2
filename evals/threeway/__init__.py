"""Public entry points for the 60 MHz architecture comparison."""

import random

from evals import pins
from evals.judges import Violation
from . import i2c, uart, usb
from .common import CLOCK, Case, check_host, check_pins

JOBS = {"i2c": i2c, "uart": uart, "usb": usb}
NOMINAL = {"i2c": 150, "uart": 521, "usb": 40}


def cases(job, clocks_per_bit, seed, count):
    """Always include the directed suite, then count additional seeded examples."""
    if job not in JOBS:
        raise ValueError(f"expected one of {list(JOBS)}")
    if type(clocks_per_bit) is not int or clocks_per_bit < 4:
        raise ValueError("clocks_per_bit must be an integer >= 4")
    if type(count) is not int or count < 0:
        raise ValueError("count must be a nonnegative integer")
    yield from JOBS[job].cases(clocks_per_bit, random.Random(seed), count)


def reference(job, clocks_per_bit):
    return JOBS[job].Reference(clocks_per_bit)


def capture(case, backend, program=b""):
    return pins.capture(backend, program, case.wires, {"peer": case.peer()}, case.limit,
                        clock_hz=CLOCK)


def judge(case, trace, host):
    changes = check_pins(case, trace)
    pins_delay = i2c.check_changes(case, changes) if case.job == "i2c" else 0
    return max(pins_delay, check_host(case, host))
