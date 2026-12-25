"""Pin-level SPI peripheral trial. One command, one computed reply, one CS.

MOSI and the response are MSB first. The controller captures leading
edges for CPHA=0, trailing edges for CPHA=1, and uses the opposite edges
for launch. The target may enable MISO at any point after command capture.
This is a receiver setup/hold test, not a qualification of all SPI devices.
"""
import argparse
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from chip import cosim
from chip.asm import image
from . import baseline, builder, sim
from .sim import ROOT

LANES = {"s13": 1, "firmware": 1, "firmware4": 4, "rules": 4}
DESIGNS = tuple(LANES)
PERIODS = ((8, 0), (8, 8), (16, 0), (6, 0))
IDLE = 12
RELEASE = 4


def s13_exe():
    sources = [*cosim.RTL, sim.RAM, ROOT / "tests/pins.cpp"]
    key = sha256(b"".join(p.read_bytes() for p in sources)).hexdigest()[:16]
    work = ROOT / "build" / "spi" / key
    work.mkdir(parents=True, exist_ok=True)
    exe = work / "Vtt_um_lanes"
    if not exe.exists():
        cmd = ["verilator", "--cc", "--exe", "--build", "-j", "2", "--Mdir", str(work),
               "--top-module", "tt_um_lanes", "-Wno-fatal", *map(str, sources)]
        with (work / "build.log").open("w") as log:
            if subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT).returncode:
                raise RuntimeError((work / "build.log").read_text()[-1600:])
    return exe


def program(design, mode, period):
    """All software is fixed before seeing a command or an inter-byte pause."""
    cpol, cpha = divmod(mode, 2)
    falling = bool(cpol ^ cpha)
    if design == "s13":
        # Retain the precomputed MSB but explicitly wait for the next
        # launch level. The 8-clock baseline otherwise mistakes a long
        # final command level for the first response sample.
        code = baseline.firmware("xor_early").replace("in p0\ngoto bit6", "in p0\nwait p1 0\ngoto bit6")
        if cpha:
            # Do not treat the initial idle SCLK as a sample. After the
            # last trailing capture there is no extra leading shift edge.
            code = code.replace("listen: wait p2 0", "listen: wait p2 0\nwait p1 0")
            code = code.replace("finish: wait p1 1\nwait p1 0\ndrive p3 Z\nwait p2 1",
                                "finish: wait p1 1\nwait p2 1\ndrive p3 Z")
        if falling:
            code = "\n".join(line[:-1] + str(1-int(line[-1])) if "wait p1 " in line else line
                             for line in code.splitlines())
        return image(cosim.PINS, [code])
    if design not in DESIGNS:
        raise ValueError(design)
    rules = builder.Rules(matched=builder.Action(xor=0xa5)) if design == "rules" else None
    profile = builder.compile_profile(builder.Frame(falling=falling), rules, "xor",
                                      lanes=LANES[design],
                                      earliest_capture=period)
    return profile.image


@dataclass(frozen=True)
class Packet:
    pads: bytes
    samples: tuple
    release: int
    command: int


def packet(mode, command, period=8, pause=0, count=16, phase=0):
    """The wire idles at CPOL during a pause and after any aborted bit cell."""
    if phase not in range(4) or mode not in range(4) or not 0 <= command <= 255 or period < 4 or period % 2 or pause < 0 or not 1 <= count <= 16:
        raise ValueError("invalid SPI transfer")
    cpol, cpha = divmod(mode, 2)
    half = period // 2
    bits = [(command << 8 | 0x69) >> k & 1 for k in range(15, -1, -1)] + [0]
    # For CPHA=1 the first valid bit appears with the leading edge. Deliberately
    # set the opposite value before that edge to expose an early sample.
    pads = [4 | (cpol << 1)] * phase + [(cpol << 1) | (bits[0] ^ cpha)] * half
    captures = []
    for k in range(count):
        captures.append(len(pads) + cpha*half)
        pads.extend([((1-cpol) << 1) | bits[k]] * half)
        pads.extend([(cpol << 1) | bits[k+1-cpha]] * (half + (pause if k == 7 else 0)))
    release = len(pads)
    pads.extend([4 | cpol << 1] * IDLE)
    return Packet(bytes(pads), tuple(captures), release, command)


def capture(design, mode, period, trials, *, exe=None, img=None):
    """Fresh host image per trial. All packets within a trial share running state."""
    if img is None:
        img = program(design, mode, period)
    idle = 4 | (mode // 2) << 1
    reset = bytes((0, idle, 2)) * 4 + bytes((0, idle, 3, 16, idle, 3))
    boot = (reset + b"".join(bytes((b, idle | 128, 3)) for b in img)
            + bytes((2, idle, 3)) + bytes((0, idle, 3))*16)
    stream, spans = bytearray(), []
    for trial in trials:
        stream.extend(boot)
        group = []
        for p in trial:
            t = len(stream) // 3
            for pads in p.pads:
                stream.extend((0, pads, 3))
            group.append((t, p))
        spans.append(group)
        stream.extend((0x70 if design == "s13" else 0x77, idle, 3))
    if exe is None:
        exe = s13_exe() if design == "s13" else sim.build(3, 3)
    raw = subprocess.run([exe], input=stream, stdout=subprocess.PIPE, check=True,
                         timeout=120).stdout
    if len(raw) != len(stream):
        raise ValueError("truncated SPI trace")
    for group in spans:
        shots = []
        for t, p in group:
            end = t + len(p.pads)
            data, oe = raw[3*t:3*end:3], raw[3*t+1:3*end:3]
            if any(b & ~8 for b in oe):
                raise ValueError("unexpected output pin")
            shots.append("".join(str((v >> 3) & 1) if e else "Z" for v, e in zip(data, oe)))
        yield shots, raw[3*end+2]


def judge(p, out):
    """Observe t-1, t and t+1 at every reply capture, including an aborted prefix."""
    if len(out) != len(p.pads) or set(out) - set("Z01"):
        raise ValueError("invalid capture")
    if any(b != "Z" for b in out[p.release+RELEASE:]):
        raise ValueError("late release")
    if len(p.samples) < 8:
        if set(out) != {"Z"}:
            raise ValueError("reply to partial command")
        return None
    origin = p.samples[7]
    if set(out[:origin+1]) != {"Z"}:
        raise ValueError("early drive")
    if len(p.samples) == 8:
        return None
    first = next((i for i, b in enumerate(out) if b != "Z"), None)
    if first is None or first >= p.samples[8]:
        raise ValueError("missing setup")
    bits = f"{p.command ^ 0xa5:08b}"
    if out[first] != bits[0]:
        raise ValueError("wrong initial bit")
    if "Z" in out[first:p.samples[-1]+2]:
        raise ValueError("drive dropped")
    for bit, t in zip(bits, p.samples[8:]):
        if out[t] != bit:
            raise ValueError("wrong data")
        if out[t-1] != bit:
            raise ValueError("setup")
        if out[t+1] != bit:
            raise ValueError("hold")
    return first - origin


def run_mode(design, mode, period, pause, full=True, *, exe=None, img=None, all_values=False):
    """Sweep four lane phases. Keep the same loaded image across all 256 commands."""
    row = dict(design=design, mode=mode, lanes=LANES[design], period=period, extra_idle=pause)
    if design == "firmware4" and period == 6 and img is None:
        # Distinguish an image rejected by the timing checker from a run.
        try:
            program(design, mode, period)
        except ValueError as exc:
            if "including setup" not in str(exc):
                raise
            return dict(row, blocked=str(exc), total=0, passed=0)
    if img is None:
        img = program(design, mode, period)
    values = range(256) if all_values or (full and (period, pause) == (8, 0)) else baseline.VALUES
    trials = []
    for phase in range(4):
        if period == 6:
            # Reload between overspeed trials. Do not charge a desynchronized
            # CPU for the previous frame's miss a second time.
            trials.extend([[packet(mode, v, period, pause, phase=phase)] for v in values])
        else:
            trials.append([packet(mode, v, period, pause, phase=phase if not i else 0)
                           for i, v in enumerate(values)])
    failures, delays, status_counts, early = Counter(), Counter(), Counter(), 0
    wire = sha256()
    for trial, (observed, status) in zip(trials, capture(design, mode, period, trials, exe=exe, img=img)):
        status_counts[status] += 1
        if status != 3:
            raise ValueError(f"unexpected final status {design} {mode}: {status:02x}")
        for p, out in zip(trial, observed):
            wire.update(p.pads)
            try:
                delay = judge(p, out)
            except ValueError as exc:
                failures[str(exc)] += 1
            else:
                delays[delay] += 1
                early += delay < period//2 + ((mode & 1) * pause)
    if sum(delays.values()) + sum(failures.values()) != len(values) * 4:
        raise ValueError("missing SPI trials")
    return dict(row, total=len(values)*4, passed=sum(delays.values()), failures=dict(failures),
                latency_histogram=dict(sorted(delays.items())), worst=max(delays, default=None),
                enabled_before_first_launch=early, final_status=dict(status_counts),
                pad_sha256=wire.hexdigest(), image_sha256=sha256(img).hexdigest())


def aborts(design, mode, *, exe=None, img=None, period=8):
    """Drop select after each incomplete bit-cell prefix, retry without resetting."""
    trials = [(packet(mode, 0x13, period, count=cut, phase=phase), packet(mode, 0x83, period))
              for cut in range(1, 16) for phase in range(4)]
    prefix, retry, status_counts = Counter(), Counter(), Counter()
    good = 0
    for pair, (traces, status) in zip(trials, capture(design, mode, period, trials, exe=exe, img=img)):
        status_counts[status] += 1
        passed = status == (3 if design == "s13" else 0x43)
        for p, out, errors in zip(pair, traces, (prefix, retry)):
            try:
                judge(p, out)
            except ValueError as exc:
                errors[str(exc)] += 1
                passed = False
        good += passed
    if sum(status_counts.values()) != len(trials):
        raise ValueError("missing abort trials")
    return dict(design=design, mode=mode, lanes=LANES[design], period=period, total=len(trials),
                passed=good, prefix_failures=dict(prefix),
                retry_failures=dict(retry), final_status=dict(status_counts))


def run():
    rows, interruptions = [], []
    for mode in range(4):
        for period, pause in PERIODS:
            same = [run_mode(d, mode, period, pause, all_values=period == 6) for d in DESIGNS]
            if len({r["pad_sha256"] for r in same if r["total"]}) != 1:
                raise ValueError("different input pins between designs")
            rows.extend(same)
        interruptions.extend(aborts(d, mode) for d in DESIGNS)
    sources = [Path(__file__), Path(baseline.__file__), Path(builder.__file__), Path(sim.__file__),
               ROOT / "arch/latency/fused.py", ROOT / "tests/pins.cpp", *sim.RTL, *cosim.RTL, sim.RAM]
    return dict(level="RTL, external digital pins", hz=48_000_000,
                contract="8 MSB-first MOSI command bits, 8 MISO bits equal to command XOR 0xa5. "
                         "12 clocks CS high. Require 1 clock setup and hold at each reply capture "
                         "and release within 4 clocks of CS high. MISO may drive after the last "
                         "command capture, even before the next launch. Half-period CS lead. "
                         "The 6-clock stress is characterized separately. No analog timing model.",
                samples="For all 4 modes, 256 values in each of 4 phases at 8 and 6 clocks/bit without a pause. "
                        "8 representative values in 4 phases elsewhere. Abort after 1..15 bit "
                        "cells, followed by a complete transaction without reset.",
                sources={str(f.relative_to(ROOT)): sha256(f.read_bytes()).hexdigest() for f in sources},
                rows=rows, aborts=interruptions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run()
    for design in DESIGNS:
        for p, pause in PERIODS:
            rows = [r for r in report["rows"] if (r["design"], r["period"], r["extra_idle"]) == (design, p, pause)]
            print(design, p, pause, sum(r["passed"] for r in rows), "/", sum(r["total"] for r in rows),
                  [r.get("worst") for r in rows])
        rows = [r for r in report["aborts"] if r["design"] == design]
        print(design, "abort+retry", sum(r["passed"] for r in rows), "/", sum(r["total"] for r in rows))
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
