"""Real devices talk, our chip listens, and sigrok says what it should have heard: python3 evals/field/heard.py can cec [--chip] [--program]

The signals are recordings that people all over the world made with a logic analyser on real devices and gave to the sigrok project: a lighting desk, a TV,
a laptop charger, a key fob, a CAN bus. The chip gets a piece of such a recording at its pins, as it was recorded, and tells its host what it understood.
sigrok's decoder reads the same piece. Both must say the same, all of it and in the same order.

Each file in `listeners/` has a program, the pieces, and two functions that bring what sigrok shows and what the chip said into the same form.
The pins that a protocol does not use get random levels. Without a name: all.
"""
import argparse
import random
import re
import sys
from collections import Counter
from importlib import import_module
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arch.lanes import Lanes
from evals.field import srd
from evals.real import play

CLOCK = 48_000_000
NAMES = sorted(p.stem for p in (Path(__file__).parent / "listeners").glob("*.py") if p.stem != "__init__")


class Piece(NamedTuple):
    """A piece of a recording, from and to in milliseconds. `wires` says which number of its signals goes to which pin.
    `complaints`: what sigrok finds wrong with the signal, {text: (how many times, why that is expected)}. Any other complaint, or another number, is a failure."""
    name: str
    file: str
    wires: dict
    begin: float
    end: float
    settings: dict = {}
    complaints: dict = {}


def load(name):
    return import_module(f"evals.field.listeners.{name}")


def cut(piece):
    """The piece as sigrok gets it: signal n is pin n"""
    whole = srd.Recording.read(srd.SIGROK / "dumps" / piece.file, sorted(set(piece.wires.values())))
    begin, end = (min(whole.length, round(t * whole.rate / 1000)) for t in (piece.begin, piece.end))
    signals = {}
    for pin, n in piece.wires.items():
        first, changes = whole.signals[n]
        level = first ^ sum(t <= begin for t in changes) % 2
        signals[int(pin[1])] = level, [t - begin for t in changes if begin < t < end]
    return srd.Recording(signals, whole.rate, end - begin)


def at_the_pins(recording, seed=0):
    """The same on the chip's clock: [(how many clocks, levels of p0 to p6)]. A pin without a signal gets a new random level now and then."""
    noise = random.Random(seed)
    clocks = int(recording.length * CLOCK / recording.rate)
    events = {0: {}}
    for n, (level, changes) in recording.signals.items():
        events[0][n] = level
        for k, t in enumerate(changes):
            events.setdefault(-int(-t * CLOCK // recording.rate), {})[n] = level ^ (k + 1) % 2        # the first clock that lies in the new sample
    free = [n for n in range(7) if n not in recording.signals]
    t = 0
    while t < clocks and free:
        events.setdefault(t, {})[noise.choice(free)] = noise.getrandbits(1)
        t += noise.randrange(1, 3000)
    levels, out, times = [1] * 7, [], sorted(t for t in events if t < clocks)
    for t, after in zip(times, times[1:] + [clocks]):
        for n, level in events[t].items():
            levels[n] = level
        out.append((after - t, tuple(levels)))
    return out


class Silent(Lanes):
    """Refuses a program that drives a pin, even for a single clock. `step` returns only the levels after the last one."""

    def tick(self):
        super().tick()
        assert all(level == "Z" for level in self.out), f"a listener drives a pin on clock {self.cycle}"


def listen(program, steps):
    """[(kind, value)]: what the program tells its host"""
    chip = Silent(play.PINS, most=4, together=True)
    chip.load(program)
    for clocks, levels in steps:
        chip.drive(dict(zip(play.PINS, map(str, levels))))
        chip.step(clocks)
    assert not chip.faults, chip.faults
    assert not any(c.late for c in chip.contexts), "an instruction came late"
    return [(kind, value) for _, kind, value in chip.host]


COMPLAINT = re.compile("warn|err|invalid|bad|unexpected|unknown|violat", re.I)


def check_complaints(lines, piece):
    """Nothing that sigrok finds wrong may be dropped in silence"""
    found = Counter(text for kind, text in lines if re.search("warn|err|invalid", kind) or COMPLAINT.search(text))
    expected = {text: count for text, (count, _) in piece.complaints.items()}
    assert found == expected, f"sigrok complains: {dict(found)}, expected {expected}"


def shown(protocol, recording, piece):
    """What sigrok shows: [(class, text)]"""
    stack = protocol.stack(piece) if hasattr(protocol, "stack") else protocol.STACK
    run = srd.Run(recording, stack)
    if run.error:
        raise run.error
    lines = [(srd.load(who).annotations[d[0]][0], d[1][0]) for who, kind, _, _, d in run.out if kind == srd.ANN]
    check_complaints(lines, piece)
    return lines


def difference(said, told):
    if said == told:
        return None
    k = next((k for k, (a, b) in enumerate(zip(said, told)) if a != b), min(len(said), len(told)))
    return f"entry {k} of {len(said)}: sigrok reads {said[k] if k < len(said) else 'nothing more'}, the chip says {told[k] if k < len(told) else 'nothing more'}"


def plus(clocks, register="A"):
    """The instruction takes at most 4095 at a time"""
    return "\n".join(f"add {register} {n}" for n in [4095] * (clocks // 4095) + [clocks % 4095] if n)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("names", nargs="*", help=" ".join(NAMES))
    a.add_argument("--chip", action="store_true", help="the Verilog must do the same as the model on every clock")
    a.add_argument("--program", action="store_true", help="print the program for the first piece")
    a = a.parse_args()
    failed = 0
    for name in a.names or NAMES:
        protocol = load(name)
        if a.program:
            print(*(g[0] for g in protocol.program(protocol.PIECES[0])), sep="\n")
        for seed, piece in enumerate(protocol.PIECES):
            what, said, clocks = None, [], 0
            try:
                recording, program = cut(piece), protocol.program(piece)
                steps = at_the_pins(recording, seed)
                clocks = sum(n for n, _ in steps)
                said = protocol.said(shown(protocol, recording, piece), piece)
                what = difference(said, protocol.told(listen(program, steps), piece)) if said else "sigrok reads nothing"
                if a.chip:
                    play.on_the_verilog(program, [list(levels) for n, levels in steps for _ in range(n)])
            except Exception as e:
                what = f"{type(e).__name__}: {e}"
            print(f"{name:8} {piece.name:34} {clocks:>9,} clocks  " + (what or f"all {len(said)} entries the same" + (", and the Verilog does what the model does" if a.chip else "")), flush=True)
            for text, (count, why) in piece.complaints.items():
                print(f"{'':8} sigrok complains, as expected: {count} x {text}. {why}", flush=True)
            failed += what is not None
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
