"""The way between the chip and the wire: pads, Tiny Tapeout's multiplexer and cables, in whole clocks."""
from collections import deque
import random

from arch.machine import Fault
from evals.judges import Violation

VERDICTS = Violation, AssertionError, RuntimeError, Fault      # what a judge, a partner that waits for ever, or the model says. Any other error is a mistake in the test and must stop it (I-060)


class Way:
    """Put in front of a model of the chip: `class Far(Way, Lanes)`. What it drives reaches the wire `late[0]` clocks later, and what is on the wire reaches it `late[1]` clocks later.

    With a third value that is true, every change comes in on that clock or on the next, by chance and for each pin on its own. That happens on the real chip, because nobody else shares its clock.

    A fourth value (pin, clocks) makes the way out of one pin longer than that of the others, since every pin has its own path. Codex Desktop found that this was missing (M-0358)."""
    late = 0, 0
    redraw = None       # None for the one draw that every sweep uses, anything else for another draw of the uneven edges and of the first levels (draws.py)
    calm = False        # True: until the first level arrives the pins show what the wire shows on its first clock, in place of any level

    def load(self, program):
        drives = super().load(program)
        out, inward, self.uneven, (slow, more) = (*self.late, *(False, (None, 0))[len(self.late) - 2:])
        if slow is not None and slow not in drives:
            raise ValueError(f"no pin {slow} here, only {sorted(drives)}: a later wire that does not exist would change nothing (I-064)")
        seed = out * 100 + inward
        self.chance = before = random.Random(seed if self.redraw is None else f"{seed} {self.redraw}")    # nobody knows what the pins see before the first level arrives
        self.going = {p: deque("Z" * (out + more * (p == slow))) for p in drives}
        self.started = False
        self.arrived, self.held, self.used = {}, {}, set()      # used: the pins that the chip ever drove, so a later wire that it only listens on is noticed
        self.coming = deque({p: before.choice("01") for p in drives} for _ in range(inward))
        return self.leave(drives)

    def leave(self, drives):
        for p, level in drives.items():
            self.going[p].append(level)
            if level != "Z":
                self.used.add(p)
        return {p: waiting.popleft() for p, waiting in self.going.items()}

    def step(self, clocks):
        if clocks != 1:
            raise ValueError("one clock at a time, since every clock has its own level on the way")
        return self.leave(super().step(1))

    def drive(self, levels):
        if self.calm and not self.started:
            self.coming = deque(dict(levels) for _ in self.coming)
        self.started = True
        self.coming.append(dict(levels))
        levels = self.coming.popleft()
        if self.uneven:
            for p, level in levels.items():
                self.held[p] = not self.held.get(p) and level != self.arrived.get(p, level) and self.chance.random() < 0.5
            levels = {p: self.arrived[p] if self.held[p] else level for p, level in levels.items()}
            self.arrived = levels
        super().drive(levels)
