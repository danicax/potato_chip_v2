"""Twelve more protocols, in `programs/`, that the chip sends and sigrok reads: python3 evals/field/more.py lin usb [--chip] [--program]

Each file there has the chip's program, the cases, the device at the other end where one answers, and the lines that sigrok must show. All of them were written
for this test, after the Verilog was frozen. Without a name: all. Like in `sent.py`, sigrok sees only the wires, and what the chip told its host is checked too.
"""
import argparse
import sys
from importlib import import_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals.field import srd
from evals.field.grid import pulses
from evals.field.sent import CLOCK, first_difference, moves
from evals.real import play

NAMES = sorted(p.stem for p in (Path(__file__).parent / "programs").glob("*.py") if p.stem != "__init__")


def load(name):
    return import_module(f"evals.field.programs.{name}")


class Talk:
    """What `play.converse` wants to know of a case"""
    def __init__(self, protocol, case):
        self.wires = {p: protocol.WIRES.get(p, "push-pull") for p in play.PINS}
        self.limit, self.protocol, self.case = protocol.limit(case), protocol, case

    def peer(self):
        nobody = dict.fromkeys(self.wires, "Z")
        if not hasattr(self.protocol, "peer"):
            while True:
                yield nobody
        device = self.protocol.peer(self.case)
        out = next(device)
        while True:
            row = yield nobody | out
            out = device.send(row)


def receiver(rows, carrier):
    """An infrared receiver: low while there is light that blinks with the carrier. Light that blinks with more than 2 % too much or too little is an error here,
    and it counts as blinking until one period after the last flash."""
    level = [r[0] for r in rows]
    flashes = [t for t in range(1, len(level)) if level[t] > level[t - 1]]
    out = [1] * len(level)
    for t, after in zip(flashes, flashes[1:] + [len(level)]):
        assert after - t > 3 * carrier or abs(after - t - carrier) * 50 <= carrier, f"a flash {after - t} clocks after the one before"
        end = after if after - t < 2 * carrier else t + carrier
        out[t:end] = [0] * (end - t)
    return [[v] for v in out[:len(level)]]


def converse(protocol, case, program, seed=0):
    """(levels on every clock as sigrok gets them, as the chip got them, what the host heard)"""
    trace, chip, seen = play.converse(Talk(protocol, case), program, seed)
    assert not chip.faults, chip.faults
    assert not any(c.late for c in chip.contexts), "a drive came late"
    rows, low = [r[:] for r in seen], getattr(protocol, "REST", ())
    for pin, mode in protocol.WIRES.items():                # noise on a wire that nobody has driven yet, or that a resistor holds low
        before = True
        for tick, row in zip(trace.ticks, rows):
            line = tick[pin]
            assert line.level != "X", f"two drive {pin} against each other"
            assert mode == "push-pull" or line.chip != "1" or getattr(protocol, "DRIVES_HIGH", False), f"{pin} is driven high"
            before = before and line.level == "Z"
            if line.level == "Z" and (before or pin in low):
                row[play.PINS.index(pin)] = 0
    if hasattr(protocol, "CARRIER"):
        rows = receiver(rows, protocol.CARRIER)
    return rows, seen, [v for _, _, v in chip.host]


def read(protocol, rows):
    """What sigrok shows: [(class, text)]"""
    recording = srd.Recording.of(rows, CLOCK, getattr(protocol, "EVERY", 1))
    run = srd.Run(recording, protocol.STACK)
    if run.error:
        raise run.error
    lines = [(srd.load(who).annotations[d[0]][0], d[1][0]) for who, kind, _, _, d in run.out if kind == srd.ANN]
    slowest, fastest = getattr(protocol, "RATE", (0, 0))        # some decoders measure the bit rate, but do not mind any
    return [line for line in lines if line[0] not in protocol.LEFT_OUT] + [("bitrate", str(d)) for _, kind, _, _, d in run.out if kind == srd.META and not slowest <= d <= fastest] + \
        moves(recording, run, protocol.STACK, protocol.LEFT_OUT, getattr(protocol, "AFTER", {}))


def lengths(protocol, rows):
    """sigrok hardly minds times. WIDTHS says for a signal how many clocks it may stay low, and how many high: {signal: ([(least, most)], [...])}. Most is None for any.
    What pulses and wires must do together stands in the function `together` of the protocol. None, or the first time that is wrong."""
    for n, allowed in getattr(protocol, "WIDTHS", {}).items():
        found = pulses(rows, n)
        if not found:
            return f"p{n} hardly moves"
        for at, level, clocks in found:
            if not any(least <= clocks and (most is None or clocks <= most) for least, most in allowed[level]):
                return f"p{n} stays {('low', 'high')[level]} for {clocks} clocks, from clock {at}"
    return protocol.together(rows) if hasattr(protocol, "together") else None


def wrong(protocol, case, rows, heard):
    """None, or what is wrong"""
    if what := first_difference(read(protocol, rows), protocol.shown(case)) or lengths(protocol, rows):
        return what
    want = [w if isinstance(w, tuple) else (w, 0xFFFF) for w in getattr(protocol, "told", lambda case: [])(case)]
    if len(want) != len(heard) or any((h ^ w) & mask for h, (w, mask) in zip(heard, want)):
        return f"the host heard {heard} instead of {want} (value, bits that count)"
    return None


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("names", nargs="*", help=" ".join(NAMES))
    a.add_argument("--chip", action="store_true", help="the Verilog must have done the same as the model on every clock")
    a.add_argument("--program", action="store_true", help="print the program of the first case")
    a = a.parse_args()
    failed = 0
    for name in a.names or NAMES:
        protocol, bad, clocks = load(name), [], 0
        cases = protocol.cases()
        if a.program:
            print(*(g[0] for g in protocol.program(cases[0])), sep="\n")
        for seed, case in enumerate(cases):
            try:
                program = protocol.program(case)
                rows, seen, heard = converse(protocol, case, program, seed)
                what = wrong(protocol, case, rows, heard)
                if a.chip:
                    play.on_the_verilog(program, seen)
                clocks += len(rows)
            except Exception as e:
                what = f"{type(e).__name__}: {e}"
            if what:
                bad.append(f"    {case.name}: {what}")
        print(f"{name:8} sigrok reads {len(cases) - len(bad)} of {len(cases)} as it must, {clocks:,} clocks" + (", the same on the Verilog" if a.chip else ""), *bad, sep="\n", flush=True)
        failed += len(bad)
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
