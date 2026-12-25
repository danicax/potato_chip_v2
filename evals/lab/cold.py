"""Independent cold acquisition test. The receiver starts at 40 clocks per bit.

Every run starts from reset and has every byte value in a shuffled order
with no gaps. This tests a sudden mismatch, distinct from the six-frame ramps.
"""
import argparse
import json
from random import Random

from evals.judges import Violation
from .contract import Case, judge
from .parallel import program
from .s13 import capture
from .traffic import uart_in


def stream(period):
    c = Case("cold", str(period), "uart-rx", 320 + 2560 * period, ("rx",))
    data = list(range(256))
    Random(43).shuffle(data)
    t = 230
    for b in data:
        t = uart_in(c, t, b, [period] * 10)
    return c


def run(period, rtl):
    c = stream(period)
    trace = capture(c.stimulus(), program(c.profile), rtl=rtl)
    reason = None
    try:
        judge(c, trace)
    except Violation as exc:
        reason = exc.rule
    return dict(period=period, level="RTL replay" if rtl else "model",
                records=len(trace.records), firstFailure=reason)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rtl", action="store_true")
    args = p.parse_args()
    print(json.dumps([run(period, args.rtl) for period in range(36, 45)], indent=2))
