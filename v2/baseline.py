"""Measure the frozen S13 CPU at the same external pins and edges as V2.

The two XOR images differ only in when they decide the first response bit.
The optimized one branches on the first input bit early but waits for the
last command edge before driving. The early strobe image relies on the
declared data setup from select. All four programs have a dedicated lane.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from chip import cosim
from chip.asm import image
from .pin_judge import check

VALUES = (0, 1, 0x53, 0x7f, 0x80, 0xa5, 0xd3, 0xff)
GAPS = (4, 6, 8, 12)
PROGRAMS = ("strobe", "strobe_early", "xor", "xor_early")
STROBE = """listen: wait p2 0
    wait p1 1
    sample p0
    branch 1 one
    drive p3 0
    goto release
one: drive p3 1
release: wait p2 1
    drive p3 Z
    goto listen"""


def firmware(job):
    if job == "strobe":
        return STROBE
    if job == "strobe_early":
        # Valid here because the peer holds DI from CS assertion through
        # the qualifying rise. Never use this if DI may arrive later.
        return """listen: wait p2 0
    sample p0
    branch 1 one
    wait p1 1
    drive p3 0
    goto release
one: wait p1 1
    drive p3 1
release: wait p2 1
    drive p3 Z
    goto listen"""
    if job not in PROGRAMS:
        raise ValueError(job)
    code = ["listen: wait p2 0"]
    if job == "xor_early":
        code += ["wait p1 1", "in p0", "if S & 1 zero"]
        for bit in (1, 0):
            code += [f"{'zero: ' if not bit else ''}wait p1 0", "loop 3 6",
                     "wait p1 1", "in p0", "wait p1 0", "wait p1 1",
                     f"drive p3 {bit}", "in p0", "goto bit6"]
    else:
        code += ["loop 3 7", "wait p1 1", "in p0", "wait p1 0", "wait p1 1", "in p0"]
    # Constants select the two literal drives for each bit of S XOR 0xa5.
    # Choose the next branch while the previous bit is still being sampled.
    for k in range(6 if job == "xor_early" else 7, -1, -1):
        code += [f"bit{k}: if S & {1 << k} one{k}"]
        for bit in (0, 1):
            prefix = f"one{k}: " if bit else ""
            if k != 7:
                code += [prefix + "wait p1 1"]
                prefix = ""
            code += [prefix + f"drive p3 {bit ^ ((0xa5 >> k) & 1)}"]
            # A synchronized wait plus drive changes the pin four cycles
            # after the prior capture, at the peer's nominal falling edge.
            code += ["wait p1 0"]
            code += [f"goto bit{k-1}" if k else "goto finish"]
    code += ["finish: wait p1 1", "wait p1 0", "drive p3 Z", "wait p2 1", "goto listen"]
    return "\n".join(code)


def stimulus(width, value, gap):
    """Pins in low-to-high order, external reference rise and capture cycles."""
    if width not in (1, 8) or not 0 <= value < (1 << width) or gap < 4:
        raise ValueError("invalid frame")
    wire = [4] * 16
    for k in reversed(range(width)):
        bit = (value >> k) & 1
        wire.extend([bit] * 4)
        if k:
            wire.extend([bit | 2] * 4)
    start = len(wire)
    high = min(gap // 2, 4)
    wire.extend([bit | 2] * high + [bit] * (gap - high))
    captures = []
    for _ in range(width):
        captures.append(len(wire))
        wire.extend([2] * 4 + [0] * 4)
    wire.extend([4] * 12)
    return [[(v >> i) & 1 for i in range(7)] for v in wire], start, captures


def measure(exe, job, value, gap):
    width = 1 if job.startswith("strobe") else 8
    pads, start, captures = stimulus(width, value, gap)
    expected = value if width == 1 else value ^ 0xa5
    # bench.sv reports uio after each rising edge. A peer sampling on edge
    # t sees the previous trace row, including one full setup cycle at t-1.
    raw = cosim.rtl(exe, [firmware(job)], pads, [0] * len(pads))
    if len(raw) != len(pads) or any(fault or late or lost for _, fault, late, lost, _ in raw):
        raise ValueError("incomplete RTL replay, CPU fault, late flag or record loss")
    if any(set(pins[:3] + pins[4:]) != {"Z"} or pins[3] not in "Z01" for pins, *_ in raw):
        raise ValueError("unexpected drive or unresolved pin")
    out = "Z" + "".join(row[0][3] for row in raw)
    return score(job, value, gap, width, start, captures, expected, out)


def score(job, value, gap, width, start, captures, expected, out):
    trace = [(8 * int(x == "1"), 8 * int(x != "Z")) for x in out]
    changes = [[t - start, x] for t, x in enumerate(out) if t == 0 or x != out[t-1]]
    first = next((t - start for t, x in enumerate(out) if x != "Z"), None)
    correct = str(expected >> (width - 1))
    first_correct = next((i - start for i, x in enumerate(out) if x == correct), None)
    failure = None
    if any(x != "Z" for x in out[:start]):
        failure = "predrive"
    else:
        try:
            check(trace, start, captures, len(out) - 1, expected)
        except ValueError as e:
            failure = str(e)
    return dict(job=job, value=value, gap=gap, first_drive=first,
                first_correct=first_correct, fail=failure, output_changes=changes)


def measure_v2(job, value, gap):
    """Require the same peer and idle host on every compared cycle."""
    from .bench import Wire
    from .builder import Frame, example
    if job not in ("xor", "strobe"):
        raise ValueError(job)
    width = 1 if job == "strobe" else 8
    pads, start, captures = stimulus(width, value, gap)
    expected = value if width == 1 else value ^ 0xa5
    p = example("echo" if width == 1 else "xor", lanes=1,
                frame=Frame(rx_bits=width, tx_bits=width))
    w = Wire(p)
    w.send(value, expected, gap)
    tr, = w.transactions
    if (tr.start - w.boot != start or [t-w.boot for t in tr.captures] != captures
            or len(pads) != w.t-w.boot):
        raise ValueError("different stimulus timing")
    for t, levels in enumerate(pads):
        pos = 3*(w.boot + t)
        if w.stream[pos+1] != sum(b << i for i, b in enumerate(levels)) or w.stream[pos+2] != 3:
            raise ValueError(f"different peer at cycle {t}")
        w.stream[pos] = 0  # S13's host is idle throughout the frame
    w.tick(ui=0x77)  # check diagnostics outside the comparison window
    pins, status = w.run(groups=3)
    if status[-1] != 3:
        raise ValueError(f"bad V2 status {status[-1]:02x}")
    if any(oe & ~8 for _, oe in pins):
        raise ValueError("V2 drove another pin")
    out = "".join(str((v >> 3) & 1) if oe else "Z" for v, oe in pins[w.boot:])
    return score(job, value, gap, width, start, captures, expected, out)


def compare_v2():
    from . import bench, builder, sim
    rows = []
    summary = {}
    for job in ("strobe", "xor"):
        values = (0, 1) if job == "strobe" else VALUES
        subset = [measure_v2(job, value, gap) for gap in GAPS for value in values]
        rejected = [r for r in subset if r["fail"] is not None]
        if rejected:
            raise ValueError(f"V2 missed a required frame: {rejected[0]}")
        rows.extend(subset)
        summary[job] = dict(
            by_gap={str(gap): sum(r["gap"] == gap for r in subset) for gap in GAPS},
            cases_per_gap=len(values),
            worst_drive=max(r["first_drive"] for r in subset),
            worst_correct=max(r["first_correct"] for r in subset))
    sources = [*sim.RTL, sim.RAM, sim.ROOT / "tests/pins.cpp",
               Path(sim.__file__), Path(builder.__file__), Path(bench.__file__)]
    return dict(level="V2 Extended RTL", active_lanes=1, groups=3, summary=summary,
                sources={str(p.relative_to(sim.ROOT)): sha256(p.read_bytes()).hexdigest()
                         for p in sources}, rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--with-v2", action="store_true")
    args = parser.parse_args()
    exe = cosim.build()
    rows = []
    for job in PROGRAMS:
        for gap in GAPS:
            for value in ((0, 1) if job.startswith("strobe") else VALUES):
                rows.append(measure(exe, job, value, gap))
    summary = {}
    for job in PROGRAMS:
        subset = [r for r in rows if r["job"] == job]
        passed = [r for r in subset if r["fail"] is None]
        if not passed:
            raise ValueError(f"no delivered response for {job}")
        summary[job] = dict(
            by_gap={str(gap): sum(r["gap"] == gap for r in passed) for gap in GAPS},
            cases_per_gap=len(subset) // len(GAPS),
            worst_drive=max(r["first_drive"] for r in passed),
            worst_correct=max(r["first_correct"] for r in passed),
            image_bytes=len(image(cosim.PINS, [firmware(job)])))
    report = dict(level="S13 RTL", hz=48_000_000, clocks_per_bit=8, active_lanes=1,
                  origin="Final command rise = 0. Output samples precede each edge. Z means undriven.",
                  inputs="DI=0 CK=1 CS_n=2 DO=3. Recreate with v2.baseline.stimulus.",
                  sources={str(p.relative_to(cosim.ROOT)): sha256(p.read_bytes()).hexdigest()
                           for p in (*cosim.RTL, cosim.MEMORY, cosim.BENCH, Path(__file__),
                                     Path(__file__).with_name("pin_judge.py"))},
                  summary=summary, rows=rows)
    if args.with_v2:
        report["v2"] = compare_v2()
        print(json.dumps(report["v2"]["summary"], indent=2))
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
