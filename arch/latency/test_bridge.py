"""Run python3 -B -m arch.latency.test_bridge with iverilog and vvp on PATH."""

from itertools import product
import os
from pathlib import Path
import random
import subprocess
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1] / "build/latency/queue-check"
MODES = {"queued": (False, False), "rx": (True, False),
         "tx": (False, True), "both": (True, True)}
PINS = ("valid", "word", "send", "dout", "overflow")


class Inputs(NamedTuple):
    run: int
    rx: int
    din: int
    take: int
    tx: int
    result: int
    grant: int


def vectors():
    rng = random.Random(0xB17E)
    reset = (0, 1, 1, 1, 1)
    drain = (1, 0, 1, 0, 1)
    fill = (1, 1, 0, 1, 0)
    controls = [reset, drain]
    # All 18 pairs of depths and sticky flag times all 32 control patterns.
    # Establish each state with stalled writes, regardless of bypass mode.
    for nr, nt, lost in product(range(3), range(3), range(2)):
        for pins in product(range(2), repeat=5):
            controls.append(reset)
            if lost:
                controls.extend([fill] * 3 + [drain] * 2)
            for i in range(max(nr, nt)):
                controls.append((1, int(i < nr), 0, int(i < nt), 0))
            controls.extend([pins, drain, drain, drain])

    # Stream all byte values first from empty, then exchanging at full depth.
    for depth in (0, 2):
        controls.extend([reset] + [fill] * depth + [(1, 1, 1, 1, 1)] * 256 + [drain] * 3)
    controls.extend([reset] + [fill] * 64 + [drain] * 4)
    for i, (run, rx, take, tx, grant) in enumerate(controls):
        yield Inputs(run, rx, i & 255, take, tx, (73 * i + 41) & 255, grant)

    for _ in range(8192):
        yield Inputs(int(rng.randrange(64) != 0), rng.randrange(2), rng.randrange(256),
                     rng.randrange(2), rng.randrange(2), rng.randrange(256), rng.randrange(2))
    for _ in range(3):
        yield Inputs(1, 0, 0, 1, 0, 0, 1)


def step(queue, bypass, offer, byte, ready):
    """Append in arrival order, retire the visible head, then enforce capacity."""
    visible = bool(queue) or (bypass and offer)
    if offer:
        queue.append(byte)
    head = queue[0] if visible else None
    if visible and ready:
        queue.pop(0)
    dropped = len(queue) > 2
    if dropped:
        queue.pop()
    return str(int(visible)), None if head is None else f"{head:02x}", dropped


def reference(stimuli, rx_bypass, tx_bypass):
    # None marks an idle data bus or the unknown flag before the first reset.
    incoming, outgoing = [], []
    overflow = None
    for p in stimuli:
        if not p.run:
            yield ("0", None, "0", None, overflow)
            incoming.clear()
            outgoing.clear()
            overflow = "0"
            continue
        valid, word, lost_rx = step(incoming, rx_bypass, p.rx, p.din, p.take)
        send, dout, lost_tx = step(outgoing, tx_bypass, p.tx, p.result, p.grant)
        yield (valid, word, send, dout, overflow)
        if lost_rx or lost_tx:
            overflow = "1"


def check(stimuli, expected, trace):
    if len(trace) != len(expected):
        raise ValueError(f"expected {len(expected)} clocks, got {len(trace)}")
    for i, (want, got) in enumerate(zip(expected, trace)):
        if len(got) != len(PINS):
            raise ValueError(f"clock {i}: malformed sample {got}")
        for pin, a, b in zip(PINS, want, got):
            if a is not None and a != b:
                raise ValueError(f"clock {i} {stimuli[i]}: {pin} expected {a}, got {b}")


def reject_faults(stimuli, expected, trace):
    """Damage real samples one pin at a time and replay them through the same judge."""
    faults = (("valid", "1", "0"), ("word", None, "xx"), ("send", "1", "0"),
              ("dout", None, "xx"), ("overflow", "1", "0"), ("overflow", "0", "1"))
    for pin, before, after in faults:
        col = PINS.index(pin)
        i = next(i for i, row in enumerate(expected)
                 if row[col] is not None and (before is None or row[col] == before))
        bad = trace.copy()
        bad[i] = trace[i].copy()
        bad[i][col] = after
        try:
            check(stimuli, expected, bad)
        except ValueError:
            continue
        raise AssertionError(f"judge accepted damaged {pin} at clock {i}")
    return len(faults)


def simulate(name):
    exe = WORK / f"{name}.vvp"
    rtl = HERE / "bridges" / f"{name}.sv"
    env = dict(os.environ, TMPDIR=str(WORK))
    subprocess.run(["iverilog", "-g2012", "-s", "queue_tb", "-o", exe, rtl, HERE / "queue_tb.sv"],
                   cwd=WORK, env=env, check=True, timeout=30)
    log = WORK / f"{name}.trace"
    with log.open("w") as out:
        subprocess.run(["vvp", exe], stdout=out, cwd=WORK, env=env, check=True, timeout=30)
    return [line.split() for line in log.read_text().splitlines()]


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    stimuli = list(vectors())
    (WORK / "vectors.txt").write_text("".join("%d %d %02x %d %d %02x %d\n" % p for p in stimuli))
    failed = False
    with (WORK / "results.log").open("w") as log:
        for name, mode in MODES.items():
            try:
                trace = simulate(name)
                expected = list(reference(stimuli, *mode))
                check(stimuli, expected, trace)
                rejected = reject_faults(stimuli, expected, trace)
                result = f"PASS {len(trace)} clocks, {rejected} damaged traces rejected"
            except (ValueError, AssertionError, OSError, subprocess.SubprocessError) as error:
                failed = True
                result = f"FAIL {error}"
            print(name, result, flush=True)
            print(name, result, file=log, flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
