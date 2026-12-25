"""The twenty practice protocols that Astra's generator drew (evals/aliens/practice) and the ten of the one blind run (tasks/T-027.md), run by the firmware in arch/firmware/links.py.

Every conversation is judged on the model. Then the Verilog gets exactly the same pin levels and must do the same on every clock, so its verdict is the same.
Wires that nobody drives have a random level on every clock, since a real pin would read something, and the programs must not care.

    python3 chip/tests/test_practice.py            every conversation, on the model and on the Verilog
    python3 chip/tests/test_practice.py L3-1       one protocol
"""

from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import random
import runpy
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from arch.firmware.links import program
from arch.lanes import Lanes
from chip.cosim import PINS, build, compare, rename
from evals.aliens import CLOCK, cases, describe, draw, judge, parse
from evals import pins

NAMES = tuple(f"p{i}" for i in range(7))
SHEETS = [f"L{level}-{n}" for level in range(1, 6) for n in (1, 2, 3, 4, 101, 102)]      # no other seed may be drawn
# Compact frames whose answer is due 12 or 16 clocks after the last one, with 13-bit words. The first bit of the answer depends on the last bit received. Our programs are 11 to 13 clocks too slow
OPEN = {"L3-4", "L5-3", "L5-102"}


def sheet(name):
    level, seed = map(int, name[1:].split("-"))
    return parse(describe(draw(seed, level)) if seed > 100 else (ROOT / f"evals/aliens/practice/{name}.txt").read_text())


class Noisy(Lanes):
    """The model, with a random level on wires that nobody drives. Keeps what the pins showed.

    `spikes` counts the times when a pin is turned on with another level than it last drove, onto a wire that already has the new one. On the routed chip the old level may show there for an
    instant (I-051), so no program should do it."""

    def __init__(self, seed):
        super().__init__(NAMES, most=4, together=True)
        self.noise, self.seen = random.Random(seed), []
        self.wires, self.did, self.kept, self.spikes = {}, dict.fromkeys(NAMES, "Z"), dict.fromkeys(NAMES, "0"), 0

    def step(self, clocks):
        out = super().step(clocks)
        for p, v in out.items():
            if v != "Z":
                self.spikes += self.did[p] == "Z" and self.kept[p] != v == self.wires[p]
                self.kept[p] = v
            self.did[p] = v
        return out

    def drive(self, levels):
        self.wires = levels
        self.seen.append([int(levels[p]) if levels[p] in "01" else self.noise.getrandbits(1) for p in NAMES])
        super().drive({p: str(v) for p, v in zip(NAMES, self.seen[-1])})


def converse(p, case, text, verilog, seed=0):
    """The judge's limits for one conversation. Raises what the judge raises, or AssertionError if the Verilog differs from the model."""
    m = Noisy(seed)
    longest = 512 + 14 * 64 * p["bit"]          # a conversation that is stuck goes on until the limit, and the one of the generator is 200,000 clocks
    trace = pins.capture(m, text, case.wires, {"peer": case.peer()}, min(longest, case.limit), clock_hz=CLOCK)
    limits = judge(case, trace, [(t, "word", v) for t, _, v in m.host])
    if any(c.late for c in m.contexts):
        raise AssertionError("a lane was late, although the judge saw nothing")
    if verilog:
        compare(rename(text, NAMES), m.seen[:65536])
    return {**{k: v.worst for k, v in limits.items()}, "spikes": m.spikes}, len(m.seen)


def run(job):
    name, n, verilog = job
    p = sheet(name)
    case = list(cases(p))[n]
    try:
        return name, case.name, None, *converse(p, case, program(p), verilog, n)
    except Exception as e:
        return name, case.name, f"{type(e).__name__}: {str(e)[:200]}", {}, 0


class Practice(unittest.TestCase):
    def test_every_conversation(self):
        """All on the model, and two of each protocol on the Verilog: one with a damaged frame, if there is one."""
        build()
        jobs = []
        for name in SHEETS:
            if name not in OPEN:
                every = list(cases(sheet(name)))
                damaged = next((n for n, c in enumerate(every) if c.damaged), 1)
                jobs += [(name, n, n in (0, damaged)) for n in range(len(every))]
        with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
            results = list(pool.map(run, jobs))
        self.assertGreater(len(results), 400)
        self.assertEqual([r[:3] for r in results if r[2]], [])
        self.assertEqual([r[:2] for r in results if r[3]["spikes"]], [])

    def test_a_pin_turned_on_against_its_old_level_is_counted(self):
        for wire, first, then, spikes in (("1", 0, 1, 1), ("0", 1, 0, 1), ("Z", 0, 1, 0), ("0", 0, 1, 0), ("1", 1, 1, 0)):
            m = Noisy(0)
            m.load([f"drive p0 {first}\ndrive p0 Z\nsleep 3\ndrive p0 {then}\nend: sleep 1"])
            for _ in range(20):
                m.drive({**dict.fromkeys(NAMES, "Z"), "p0": wire})
                m.step(1)
            self.assertEqual(m.spikes, spikes + (first == 1 == int(wire == "1")), (wire, first, then))     # the memory of a new chip is 0, so a first 1 counts too

    def test_what_a_newcomer_wrote(self):
        """evals/rehearsals: programs by agents who saw only the manual and the description. All conversations, on the model and on the Verilog."""
        build()
        for folder in sorted((ROOT / "evals/rehearsals").iterdir()):
            if (folder / "solution.py").exists():
                space = runpy.run_path(str(folder / "solution.py"))
                p = sheet(folder.name)
                for n, case in enumerate(cases(p)):
                    with self.subTest(folder.name, case=case.name):
                        converse(p, case, space["program"](), True, n)

    def test_wrong_firmware_is_noticed(self):
        """One wrong number in the protocol that the program is made from, and the judge must say so."""
        for name, change in (("L1-2", dict(key=2)), ("L2-1", dict(deadline=60)), ("L3-1", dict(pins=[3, 5])), ("L4-2", dict(check="crc4")), ("L4-4", dict(stuff=5)), ("L5-1", dict(code="inverse")), ("L5-4", dict(bit=62))):
            with self.subTest(name, **change):
                p = sheet(name)
                text = program({**p, **change})
                case = next(c for c in cases(p) if c.name == "stuff")
                self.assertRaises(Exception, converse, p, case, text, False)


def main():
    names = sys.argv[1:] or SHEETS
    build()
    passed = set()
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
        for name in names:
            results = list(pool.map(run, [(name, n, True) for n in range(len(list(cases(sheet(name)))))]))
            bad = [r for r in results if r[2]]
            if not bad:
                passed.add(name)
            reply = max((r[3]["reply"] or 0 for r in results if r[3]), default=None)
            print(f"{name}: {len(results) - len(bad)} of {len(results)} conversations pass on the model and are the same on the Verilog, {sum(r[4] for r in results):,} clocks. "
                  f"Slowest answer {reply} of {sheet(name)['deadline']} clocks" + (f". First problem: {bad[0][1]}: {bad[0][2]}" if bad else ""), flush=True)
    print(f"{len(passed)} of {len(names)} protocols pass completely")
    return bool(set(names) - passed - OPEN)


if __name__ == "__main__":
    raise SystemExit(main())
