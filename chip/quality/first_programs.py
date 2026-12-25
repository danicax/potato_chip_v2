"""Would the first programs for a finished chip notice a mistake in the part of the chip that talks to the host?

    python3 -B chip/quality/first_programs.py [--jobs 4]       output saved in chip/quality/first_programs.txt

chip/bringup.py makes the steps that a host runs on a finished chip to tell a healthy one from a broken one. Its programs, which the entry's
own test (submission/test/test.py) plays too, were written to use every instruction except `take`, and every lane, memory word and pin. Nobody had asked what they
use of the host's side: loading, starting, messages to a running chip, records, the status. Here each mistake that was planted in that
part for the proofs is put into the Verilog, one at a time, and the steps are played through a slow host, one after the other without a
reset in between, as chip/board.py does. A mistake is noticed if any answer or any status byte differs from what the model wrote down.

The first measurement, of the programs alone, was 41 of 87. They sent no word and wrote no shared register, and nothing was left over
from one step for the next start to clear. The conversations at the end of the steps (bringup.talks) were written for that, and the
output says for each mistake whether only they notice it.

The mistakes are not mine alone: 40 are Claude's (evals/formal/claude/run.py) and 47 are Astra's (evals/formal/astra/cases.py), written
apart, each a change to chip/rtl/tt_lanes.sv that one of the two sets of proofs refuses. They are mistakes of design, not of manufacture,
but each stands for a place in the logic that a broken wire could hit too.

Level: RTL, a slow host at 5 clocks for a byte, nothing connected to the pins. Not measured here: a fast host, and single wires stuck in
the routed gates (evals/CAVEATS.md, row 17).
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from chip import bringup, host
from chip.tests.test_bringup import visit
from chip.tests.test_wild import MEMORY, PERIOD, TOOLS, Bench
from evals.formal.astra import cases as astra
from evals.formal.astra.run import change
from evals.formal.claude import run as claude

TOP = (ROOT / "chip/rtl/tt_lanes.sv").read_text()


def mistakes():
    """[(whose, name, the changed Verilog)]"""
    out = [("Claude", name, claude.once(TOP, old, new)) for name, old, new in claude.BROKEN]
    return out + [("Astra", name, change(TOP, fault.old, fault.new)) for name, fault in astra.FAULTS.items()]


def build(folder, top):
    """This chip on the bench of the tests for an untidy world, which here prints what the host reads in binary: in hex one unknown bit hides the
    three beside it, so a status byte with its bit of room in order counted as wrong (I-169, found by Astra)"""
    text = (ROOT / "chip/tests/wild_tb.sv").read_text()
    if text.count('"U %0d %h", value, uo') != 1:
        raise RuntimeError("chip/tests/wild_tb.sv prints what the host reads in another way")
    Path(folder, "bench.sv").write_text(text.replace('"U %0d %h", value, uo', '"U %0d %b", value, uo'))
    Path(folder, "top.sv").write_text(top)
    exe = Path(folder, "chip.vvp")
    subprocess.run([TOOLS / "iverilog", "-g2012", "-s", "wild_tb", "-o", exe, Path(folder, "bench.sv"), Path(folder, "top.sv"), ROOT / "chip/rtl/lane_group.sv", MEMORY], check=True)
    return exe


def seen(exe, folder, steps):
    """What a slow host is shown when it runs these steps one after the other without a reset in between, as chip/board.py does: every byte that it asked for,
    as (value, the bits that are known). And what it must be shown: [(name of the step, value, which bits count)], one for each byte."""
    b = Bench(random.Random(5))
    b.wake()
    want = visit(b, steps)
    file = Path(folder, "events.txt")
    file.write_text("\n".join(f"{t} {w} {v}" for t, w, v in sorted([*b.events, (b.now + 20 * PERIOD, 30, 0)], key=lambda e: e[0])))
    out = subprocess.run([TOOLS / "vvp", "-n", exe, f"+file={file}", f"+period={PERIOD}", "+taps=0", "+back=1"], check=True, capture_output=True, text=True).stdout.splitlines()
    return [read_bits(w[2]) for w in (line.split() for line in out if line) if w[0] == "U"], want


def play(exe, folder, steps):
    """The same, with each byte that is not wholly known as None"""
    bits, want = seen(exe, folder, steps)
    return [value if known == 0xFF else None for value, known in bits], want


def read_bits(text):
    """(value, the bits that are known) of a byte in binary, where x and z are bits that are not. I-170, found by Astra: z was not read at all,
    and the whole byte stopped the measurement"""
    if len(text) != 8 or set(text) - set("01xz"):
        raise RuntimeError(f"not a byte in binary: {text!r}")
    return int(text.replace("x", "0").replace("z", "0"), 2), int("".join("1" if bit in "01" else "0" for bit in text), 2)


def first(top, steps):
    """The first step in which this chip shows the host something else than was written down, or None"""
    with tempfile.TemporaryDirectory() as folder:
        bits, want = seen(build(folder, top), folder, steps)
    if len(bits) != len(want):
        raise RuntimeError(f"{len(bits)} answers to {len(want)} questions")
    # Only the bits that count are looked at: one of them unknown, or known and wrong, is noticed. I-163 and I-169, found by Astra: an unknown
    # clock byte counted, and so did unknown bits of a status byte beside the bit of room
    return next((name for (byte, known), (name, value, mask) in zip(bits, want) if mask & ~known or (byte ^ value) & mask & known), None)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--jobs", type=int, default=4)
    a = a.parse_args()
    programs, talks = bringup.steps(), bringup.talks()
    print(f"FIRST PROGRAMS: do the steps of chip/bringup.py notice a mistake in the chip's host side? {len(programs)} programs, then {len(talks)} conversations. RTL, slow host, one mistake at a time.")
    if first(TOP, programs + talks) is not None:
        print("   the chip as it is does not give the answers that were written down")
        return 1
    print("   the chip as it is: every answer and every status byte as written down")
    every = mistakes()
    with ThreadPoolExecutor(a.jobs) as pool:
        found = list(pool.map(lambda m: first(m[2], programs + talks), every))
    late = {s["name"] for s in talks}               # the conversations come last, so a mistake that one of them is the first to notice passed every program
    for whose in ("Claude", "Astra"):
        rows = [(name, step) for (who, name, _), step in zip(every, found) if who == whose]
        print(f"   {whose}'s {len(rows)} mistakes: {sum(1 for _, step in rows if step)} noticed, {sum(1 for _, step in rows if not step)} not. By the programs alone: {sum(1 for _, step in rows if step and step not in late)}")
        for name, step in rows:
            print(f"      {name}: " + (f"noticed by `{step}`" + (", and by no program" if step in late else "") if step else "NOT NOTICED, every step passes"))
    missed = found.count(None)
    print(f"   {len(every) - missed} of {len(every)} noticed, {sum(1 for step in found if step and step not in late)} of them by the programs alone. On a chip with one of the other {missed}, every step passes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
