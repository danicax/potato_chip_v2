"""How late may signals arrive? python3 evals/far/far.py [protocols] [--most 8] [--jobs 4]

All other tests connect the chip to its partner with wires that take no time. In reality there are pads, Tiny Tapeout's multiplexer and cables. Tiny Tapeout measured up to 20 ns for the way
in and out again, which is one clock of 48 MHz. Here everything that the chip drives reaches the wire some clocks later, and everything on the wire reaches the chip some clocks later.
The partner and the judge sit at the wire. The programs are those of `evals/real` and `evals/field`, without any change, and so are the judges.

For each protocol the delay grows until a case fails: on the way out, on the way in, the same on both, and the same on both with changes that come in
unevenly: on that clock or the next, for each pin on its own, because the partner does not share the chip's clock. "Skew" makes the way out of one pin longer than that of the others, each pin in turn. It must survive what GOAL says, in clocks.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arch.lanes import Lanes
from evals.far.way import Way
from evals.field import more
from evals.real import play

GOAL = {"out": 2, "in": 2, "both": 1, "uneven": 1, "skew": 1}      # 42 ns in all, twice the worst that Tiny Tapeout measured
# Our check of the sender wants both wires of USB to change on one clock. The standard allows a receiver to see both low for 210 ns in between (low speed, USB 2.0, TLST), which is 10 clocks.
# With one clock sigrok still reads every message, with two it takes the first gap for a keep-alive
LESS = {("usb", "skew"): 0}
REAL, FIELD = play.SHORT + play.LONG, list(more.NAMES)


class Far(Way, Lanes):
    pass


def wrong(name, number, out_late, in_late, uneven=False, noise=0, slow=(None, 0)):
    """None, or what the judge of this protocol says about one case. `noise` chooses other random levels for the wires that nobody drives."""
    seed = number + 1000 * noise
    try:
        with mock.patch.object(play, "Lanes", Far), mock.patch.object(Far, "late", (out_late, in_late, uneven, slow)):
            if name in REAL:
                judge = play.load(name, "judge")
                case = play.cases(name, judge)[number]
                trace, chip, _ = play.converse(case, play.load(name, "solution").program(), seed)
                judge.judge(case, trace, [(t, "word", v) for t, _, v in chip.host])
                if chip.faults or chip.full is not None or any(c.late for c in chip.contexts):
                    return "a lane failed, came late, or lost a record"
                return None
            protocol = more.load(name)
            case = protocol.cases()[number]
            rows, _, heard = more.converse(protocol, case, protocol.program(case), seed)
            return more.wrong(protocol, case, rows, heard)
    except AssertionError as e:
        return str(e) or "the judge says no"


def count(name):
    return len(play.cases(name, play.load(name, "judge"))) if name in REAL else len(more.load(name).cases())


def limit(name, pool, most, noises=1):
    """({way: clocks survived}, what failed first)"""
    found, why = {}, []
    for way in GOAL:
        for late in range(most + 1):
            delay = (late * (way not in ("in", "skew")), late * (way not in ("out", "skew")), way == "uneven")
            slow = [(p, late) for p in play.PINS[:4]] if way == "skew" else [(None, 0)]         # no program uses more than four pins
            jobs = [(k, pool.submit(wrong, name, k, *delay, n, s)) for k in range(count(name)) for n in range(noises) for s in slow]
            bad = [(k, j.result()) for k, j in jobs if j.result()]
            if bad:
                found[way] = late - 1
                why.append(f"{way} {late}: {len(bad)} of {len(jobs)} conversations, first case {bad[0][0]}: {bad[0][1]}")
                break
        else:
            found[way] = most
    return found, why


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("names", nargs="*", metavar="protocol", help=" ".join(REAL + FIELD))
    a.add_argument("--most", type=int, default=8)
    a.add_argument("--noises", type=int, default=3, help="how many sets of random levels on undriven wires")
    a.add_argument("--jobs", type=int, default=4)
    a = a.parse_args()
    if unknown := set(a.names) - set(REAL + FIELD):
        raise SystemExit(f"there is no {', '.join(sorted(unknown))}. Choose from: {' '.join(REAL + FIELD)}")
    failed = 0
    with ProcessPoolExecutor(a.jobs) as pool:
        for name in a.names or play.SHORT + ["mdio", "i2s", "jtag", "usb", "pd"]:
            found, why = limit(name, pool, a.most, a.noises)
            ok = all(found[way] >= LESS.get((name, way), GOAL[way]) for way in GOAL)
            failed += not ok
            print(f"{name:8} {'fine ' if ok else 'SHORT'}", *(f"{way} {n}{' or more' if n == a.most else ''}".ljust(14) for way, n in found.items()))
            print(*("    " + w[:210] for w in why), sep="\n", end="\n" if why else "", flush=True)
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
