"""Why uneven edges change the UART answer: python3 -B evals/far/uart_edges.py     (model, a minute)

The UART job asks which of 25 guesses, five rates in five formats, still fit what was heard. Each guess samples the wire on exact clocks. This takes
the judge's own decoder (evals/threeway/uart.py, Reference), notes on which clocks each guess samples when nothing is late, and then counts, for every
guess whose answer changes once edges arrive unevenly, how far its nearest sample is from the nearest edge on the wire.

Then the chip itself, on the 25 conversations that send one byte at one rate in one format: does it ever rule out the format that was really sent?
Saved output: uart_edges.txt
"""
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals.far import jobs
from evals.far.sample import sample
from evals.far.way import Way
from evals.mystery_uart import vectors
from evals.threeway import capture, uart


class Noting(uart.Reference):
    """the judge's decoder, which also notes what the wire showed and when each guess sampled"""

    def load(self, program):
        self.shown, self.sampled = [], {}
        return super().load(program)

    def schedule(self, i, start, j, parity):
        super().schedule(i, start, j, parity)
        baud = self.formats[i]["baud"]
        self.sampled.setdefault(i, set()).add(start + ((2 * j + 1) * uart.CLOCK + baud) // (2 * baud))        # as Reference.schedule

    def step(self, clocks):
        for _ in range(clocks):
            self.shown.append(int(self.pins["rx"]))
            drives = super().step(1)
        return drives


class Far(Way, Noting):
    pass


def answer(decoder):
    return decoder.host[-1][2]


def main():
    for speed, draws in ((56, 20), (521, 6)):
        gaps, kinds, where = Counter(), Counter(), Counter()
        for case in sample("uart", speed):
            exact = Noting(speed)
            capture(case, exact, None)
            edges = {t for t in range(1, len(exact.shown)) if exact.shown[t] != exact.shown[t - 1]}        # the first clock with the new level
            on_edge = any(t in edges or t + 1 in edges for times in exact.sampled.values() for t in times)
            moved = 0
            for draw in range(draws):
                for lag in (0, 1, 2):
                    late = Far(speed)
                    late.late, late.redraw, late.calm = (lag, lag, True), draw, True
                    capture(case, late, None)
                    changed = answer(exact) ^ answer(late)
                    moved += changed != 0
                    for i in range(25):
                        if changed >> i & 1:
                            gap = min((abs(t - e) for t in exact.sampled.get(i, ()) for e in edges), default=None)
                            gaps["on the clock of an edge" if gap == 0 else "next to one" if gap == 1 else "farther"] += 1
                            if gap != 0:
                                where[case.name] += 1
            kinds[("a guess samples on an edge or the clock before" if on_edge else "no guess samples there"), ("changes" if moved else "never changes")] += 1
        print(f"UART at {speed} clocks per bit, {len(sample('uart', speed))} conversations, {3 * draws} trials each")
        print("    guesses whose answer changed, by where their nearest sample is:", dict(gaps))
        print("    those not on the clock of an edge are in:", dict(where))
        print("    conversations:", {" and ".join(k): n for k, n in sorted(kinds.items())})
        trials = ruled_out = 0
        for case in sample("uart", speed):
            if case.name.startswith("rate-"):
                _, rate, fmt = case.name.split("-")
                sent = int(rate) * len(vectors.FORMATS) + vectors.FORMATS.index(fmt)        # the guesses are in this order: every format of the slowest rate first
                for draw in range(draws):
                    for lag in (0, 1, 2):
                        chip = jobs.Far(tuple(case.wires), most=4, together=True)
                        chip.late, chip.redraw, chip.calm = (lag, lag, True), draw, True
                        capture(case, chip, jobs.PROGRAMS["uart"](speed))
                        trials += 1
                        ruled_out += not answer(chip) >> sent & 1
        print(f"    the chip, 25 conversations that send one byte in one format: it rules out the format really sent in {ruled_out} of {trials} trials")


if __name__ == "__main__":
    main()
