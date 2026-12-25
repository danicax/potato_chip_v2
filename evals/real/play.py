"""Play real protocols through the chip and judge them: python3 evals/real/play.py can swd [--chip] [--program]

Without a name: the seven short ones, in one or two minutes. `all` adds DMX512, DALI and NEC, which take millions of clocks and a few minutes.
With --chip the Verilog gets the same levels, and must do the same on every clock. That needs Icarus Verilog, and is left out for conversations of more than 400,000 clocks.
With --every there are more cases than those of the judge: all 64 values for WS2812 and CAN, and for I2C a clock that the other device holds at each of the 38 pulses.
With --program the program is printed.

Every case runs on the model of the chip. The partner is the other device. The judge sees only the wires and what the chip told its host. Both are in `judge.py`, which the author of the program had not seen.
Wires that nobody drives get random levels, the same in every run.
"""

import argparse
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from arch.lanes import Lanes
from evals import pins

SHORT = ["ws2812", "spi", "i2c", "onewire", "ps2", "can", "swd"]
LONG = ["dmx512", "dali", "nec"]
PINS = tuple(f"p{i}" for i in range(7))


def load(name, part):
    spec = spec_from_file_location(f"{name}_{part}", HERE / name / f"{part}.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def converse(case, program, seed):
    """The wires on every clock, the chip afterwards, and the levels that its pins saw. The other device reacts one clock later."""
    chip, noise, seen, known = Lanes(PINS, most=4, together=True), random.Random(seed), [], {}
    trace, peer = pins.Trace(case.wires, clock_hz=48_000_000), case.peer()
    out, other = chip.load(program), next(peer)
    for clock in range(case.limit):
        key = (tuple(out.items()), tuple(other.items()))
        if key not in known:                    # long conversations repeat a few situations millions of times
            known[key] = pins.sample(case.wires, out, {"peer": other})
        row = known[key]
        trace.ticks.append(row)
        seen.append([int(row[p].level) if row[p].level in "01" else noise.getrandbits(1) for p in PINS])
        chip.drive(dict(zip(PINS, map(str, seen[-1]))))
        out = chip.step(1)
        try:
            other = peer.send(row)
        except StopIteration:
            break
    return trace, chip, seen


def on_the_verilog(program, seen):
    """AssertionError if the Verilog, with the same levels at its pins, differs from the model on any clock"""
    from chip import cosim
    longer = len(seen) > 65536
    exe = cosim.build(flags=(f"-Pbench.ROOM={len(seen) + cosim.DRAIN}",)) if longer else None
    cosim.compare(cosim.rename(program, PINS), seen, exe=exe, room=longer)


def cases(name, judge, every=False):
    chosen = judge.cases()
    if every and name in ("ws2812", "can"):      # their cases are a name and one value of six bits
        chosen += [judge.Case(f"value-{v:02x}", v) for v in range(64) if v not in [c[1] for c in chosen]]
    if every and name == "i2c":
        chosen += [judge.Case(f"held-at-{k}", 0x5A, {k: 900}) for k in range(1, 39)] + [judge.Case("held-always", 0xA5, dict.fromkeys(range(1, 39), 620))]
    return chosen


def play(name, verilog=False, every=False):
    """[(case, what is wrong or None, clocks, whether the Verilog was compared)]"""
    program, judge, results = load(name, "solution").program(), load(name, "judge"), []
    for seed, case in enumerate(cases(name, judge, every)):
        trace, chip, seen = converse(case, program, seed)
        compared = verilog and len(seen) <= 400_000
        try:
            judge.judge(case, trace, [(t, "word", v) for t, _, v in chip.host])
            if chip.faults or chip.full is not None or any(c.late for c in chip.contexts):
                raise AssertionError("a lane failed, came late, or lost a record")
            if compared:
                on_the_verilog(program, seen)
            wrong = None
        except AssertionError as e:
            wrong = str(e) or "the judge says no"
        results.append((case.name, wrong, len(seen), compared))
    return results


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("names", nargs="*", metavar="protocol", help=", ".join(SHORT + LONG) + " or all")
    a.add_argument("--chip", action="store_true")
    a.add_argument("--every", action="store_true")
    a.add_argument("--program", action="store_true")
    a = a.parse_args()
    names = SHORT + LONG if a.names == ["all"] else a.names or SHORT
    if set(names) - set(SHORT + LONG):
        raise SystemExit(f"there is no {', '.join(sorted(set(names) - set(SHORT + LONG)))}. Choose from: {' '.join(SHORT + LONG)}")
    failed = 0
    for name in names:
        if a.program:
            texts = [p if isinstance(p, str) else p[0] for p in load(name, "solution").program()]
            print("\n\n".join(t.strip("\n") for t in texts if t.strip()) + "\n", flush=True)
        results = play(name, a.chip, a.every)
        bad = [r for r in results if r[1]]
        failed += len(bad)
        both = sum(r[3] for r in results)
        print(f"{name:8} {len(results) - len(bad)} of {len(results)} right, {sum(r[2] for r in results):,} clocks on the model" + (f", {both} of them also on the Verilog" if a.chip else ""), flush=True)
        for case, wrong, *_ in bad:
            print(f"    {case}: {wrong}")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
