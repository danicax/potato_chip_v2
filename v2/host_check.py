"""Reproduce I-244 on the fast host, both with and without write contention.

One array of 9-bit bus symbols drives the DUT and the scoreboard. No implicit
reader runs beside that schedule. The small oracle only knows this test
program's five issue times and the documented four-record FIFO, not the CPU.
"""
import argparse
from collections import deque
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import subprocess
from tempfile import TemporaryDirectory

from chip.asm import image

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = "host byte 1\nhost byte 2\nhost byte 3\nhost byte 4 @18\nhost byte 5"
ISSUES = {4: 1, 5: 2, 6: 3, 7: 4, 25: 5}
READ, STATUS = 0x60, 0x70
BENCH, MEMORY = "chip/tests/bench.sv", "pulse/rtl/sram_256x32_sim.v"
SOURCES = {
    "v1": ["chip/rtl/tt_lanes.sv", "chip/rtl/lane_group.sv"],
    "v2": ["v2/rtl/tt_lanes.sv", "v2/rtl/lane_group.sv", "v2/rtl/reaction.sv"],
}


def schedule(writes=(), pauses=(), clocks=60):
    """Reserve each three-cycle shared-register-7 write before filling reads.

    Each (start, value) specifies the first of the three bus cycles. A status
    query follows the traffic and drain. Neither overlapping nor partial writes
    can turn into an apparently successful trial.
    """
    bus = [READ] * clocks
    for tick in pauses:
        if not 0 <= tick < clocks:
            raise ValueError("idle clock out of range")
        bus[tick] = 0
    for tick, value in writes:
        if not 0 <= tick <= clocks - 3 or not 0 <= value <= 65535:
            raise ValueError("invalid host write")
        if bus[tick:tick+3] != [READ] * 3:
            raise ValueError("overlapping bus reservations")
        bus[tick:tick+3] = [0x117, 0x100 | (value & 255), 0x100 | (value >> 8)]
    return tuple(bus + [STATUS])


def cases(count, seed):
    yield "blocked", schedule([(5 + 3*i, i + 1) for i in range(7)])
    yield "free", schedule()
    # Finishing the first read on the issue edge is already too late. The
    # drop decision uses the pre-edge full flag, not the count after the pop.
    yield "pop_on_issue", schedule(pauses=range(5, 21))
    yield "pop_before_issue", schedule(pauses=range(5, 20))
    rng = Random(seed)
    for n in range(count):
        writes, pauses, tick = [], [], 0
        load = rng.random()
        while tick <= 30:
            if rng.random() < load:
                writes.append((tick, rng.randrange(65536)))
                tick += 3
            else:
                if rng.random() < .35:
                    pauses.append(tick)
                tick += 1
        yield f"random-{n}", schedule(writes, pauses)


def oracle(bus):
    """Per-clock pair (pre-edge consumed byte or None, post-edge sticky loss)."""
    fifo = deque()
    lost = False
    for tick, symbol in enumerate(bus):
        full = len(fifo) == 4
        byte = None
        if symbol == READ:
            byte = 0
            if fifo:
                byte = fifo[0].popleft()
                if not fifo[0]:
                    fifo.popleft()
        if tick in ISSUES:
            if full:
                lost = True
            else:
                fifo.append(deque([0x10, tick, 0, ISSUES[tick], 0]))
        yield byte, lost
    if fifo:
        raise ValueError("host schedule ended before draining the queue")


def verify(bus, trace):
    """Decode only real read cycles. Check sticky loss independently via status."""
    if len(trace) != len(bus) or not bus or bus[-1] != STATUS:
        raise AssertionError("missing cycles or final status")
    expected = list(oracle(bus))
    records, partial, first_loss = [], [], None
    for tick, ((shown, lost), (byte, dropped)) in enumerate(zip(trace, expected)):
        if lost != dropped:
            raise AssertionError(f"clock {tick}: loss={lost}, expected {dropped}")
        if lost and first_loss is None:
            first_loss = tick
        if bus[tick] == STATUS and bool(shown & 4) != dropped:
            raise AssertionError(f"clock {tick}: external status disagrees with loss")
        if bus[tick] != READ:
            continue
        if shown != byte:
            raise AssertionError(f"clock {tick}: read {shown}, expected {byte}")
        if not partial and shown == 0:
            continue
        partial.append(shown)
        if len(partial) == 5:
            records.append([partial[1] | partial[2] << 8, partial[3] | partial[4] << 8])
            partial.clear()
    if partial:
        raise AssertionError("truncated record")
    return {"records": records, "first_loss": first_loss}


def simulate(folder, bus):
    """Use the ordinary port loader. Read uo before and the loss tap after the edge."""
    def hexfile(name, values):
        (folder / f"{name}.hex").write_text("".join(f"{v:x}\n" for v in values))

    data = image([], [PROGRAM])
    hexfile("image", data)
    hexfile("host", bus)
    hexfile("pads", [0x7f] * len(bus))
    subprocess.run(["vvp", "-n", "host.vvp", f"+size={len(data)}",
                    f"+clocks={len(bus)}", "+folder=."], cwd=folder, check=True,
                   stdout=subprocess.DEVNULL, timeout=30)
    trace = []
    for line in (folder / "trace.txt").read_text().splitlines():
        _, enables, fault, late, lost, shown = line.split()
        if any(int(x, 16) for x in (enables, fault, late)):
            raise AssertionError(f"unexpected drive, fault or timing failure at {len(trace)}")
        trace.append((int(shown, 16), int(lost, 16)))
    return trace


def run(target, count=64, seed=244):
    if count < 0:
        raise ValueError("negative number of trials")
    sources = [ROOT / p for p in (*SOURCES[target], BENCH, MEMORY)]
    report = {"level": "RTL", "target": target, "seed": seed, "random_trials": count,
              "random_losses": 0, "cycles": 0, "directed": {},
              "sources": {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
                          for p in sources}}
    work = ROOT / "build"
    work.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=work, prefix="host-") as tmp:
        folder = Path(tmp)
        subprocess.run(["iverilog", "-g2012", "-s", "bench", "-o", "host.vvp",
                        *sources], cwd=folder, check=True, timeout=60)
        for name, bus in cases(count, seed):
            result = verify(bus, simulate(folder, bus))
            report["cycles"] += len(bus)
            if name.startswith("random-"):
                report["random_losses"] += int(result["first_loss"] is not None)
            else:
                report["directed"][name] = result
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=["both", *SOURCES], default="both")
    parser.add_argument("--trials", type=int, default=64)
    parser.add_argument("--seed", type=int, default=244)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    targets = SOURCES if args.target == "both" else [args.target]
    reports = [run(target, args.trials, args.seed) for target in targets]
    text = json.dumps(reports, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
