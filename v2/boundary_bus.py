"""Reactive peers on the registered G3 pins, including a stuck target and RC sensitivity."""
import ctypes
from hashlib import sha256
import math
import random
import subprocess
import sys

from chip import asm, host
from evals import pins
from evals.real import play
from experiments import registered_oe as oe
from v2 import bounded_i2c
from v2.physical import ROOT

WORK = ROOT / "build/boundary"
check = oe.require


def simulator(source=None):
    driver = ROOT / "tests/live_pins.cpp"
    source = source or oe.design()
    key = sha256(source.encode() + oe.RAM.read_bytes() + driver.read_bytes()).hexdigest()
    folder = WORK / key[:16]
    folder.mkdir(parents=True, exist_ok=True)
    lib = folder / "pins.so"
    if not lib.exists():
        project = folder / "project.sv"
        project.write_text(source)
        link = "-dynamiclib" if sys.platform == "darwin" else "-shared"
        with (folder / "build.log").open("w") as log:
            subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "2", "-DSIM",
                            "--Mdir", folder / "obj", "--top-module", "tt_um_lanes", "-Wno-fatal",
                            "-CFLAGS", "-fPIC", "-LDFLAGS", link, "-o", lib, project, oe.RAM, driver],
                           check=True, timeout=240, stdout=log, stderr=subprocess.STDOUT)
    tick = ctypes.CDLL(str(lib)).tick
    tick.argtypes = [ctypes.c_uint] * 3
    tick.restype = ctypes.c_uint
    return tick


def load(tick, image, reset=True):
    if reset:
        for ctl in [2]*4 + [3]*3:
            check(not tick(0, 127, ctl) & 0xff00, "drive on reset")
    for data, byte in host.load(image):
        q = tick(byte, 127 | (data << 7), 3)
        check(not q & 0xff00, "drive while loading")
    return q


def rise_samples(ohm, pf):
    # First-order rise to a hypothetical 0.7 VDD, rounded up to chip clocks.
    return math.ceil(-math.log(.3) * ohm * pf * 1e-12 * 48e6)


def exchange(tick, case, image, seed=0, reset=True, rise=0, stuck=False):
    q = load(tick, image, reset)
    rng = random.Random(seed)
    peer = case.peer()
    other = next(peer)
    trace = pins.Trace(case.wires, clock_hz=48_000_000)
    cache, data, ready = {}, [], [0, 0]
    started = None
    for t in range(case.limit):
        oe_bits = (q >> 8) & 255
        check(not oe_bits & 128, "host pin driven")
        key = oe_bits, q & oe_bits, tuple(other[p] for p in play.PINS)
        if key not in cache:
            drive = {p: str(q >> i & 1) if oe_bits >> i & 1 else "Z"
                     for i, p in enumerate(play.PINS)}
            row = pins.sample(case.wires, drive, {"peer": other})
            for p, line in row.items():
                check(line.level != "X", "bus conflict")
                if case.wires[p] == pins.PUSH_PULL:
                    check(line.chip == "Z" or other[p] == "Z", "shared push-pull drive")
                else:
                    check(line.chip != "1", "active high on open drain")
            mask = sum((row[p].level == "1") << i for i, p in enumerate(play.PINS))
            floating = sum((row[p].level == "Z") << i for i, p in enumerate(play.PINS))
            cache[key] = row, mask, floating
        row, mask, floating = cache[key]
        if rise:
            row = row.copy()
            for i, p in enumerate(("p0", "p1")):
                if row[p].level == "0":
                    ready[i] = t + 1 + rise
                elif t < ready[i]:
                    row[p] = row[p]._replace(level="0")
                    mask &= ~(1 << i)
        if stuck and other["p0"] == "0" and started is None:
            started = t
        if started is not None:
            check(other["p0"] == "0", "target released early")
        trace.ticks.append(row)
        q = tick(0x60, mask | (floating & rng.getrandbits(7)), 3)
        # Poll one byte per clock. Within a five-byte record zero is data.
        byte = q >> 16
        if byte or len(data) % 5:
            data.append(byte)
        try:
            other = peer.send(row)
        except StopIteration:
            check(t == case.limit - 1, "peer ended early")
    records = host.records(data)
    check(len(records) * 5 == len(data), "truncated or extra record")
    check(all((k, g, lane) == (1, 0, 0) and len(v) == 1 for k, g, lane, _, v in records),
          "unexpected record source")
    status = [tick(0x70 + i, mask, 3) >> 16 for i in range(3)]
    check(not any(s & 0x1c for s in status), "fault, late issue or lost record")
    return trace, [(t, "word", v[0]) for _, _, _, t, v in records], started, status[0]


def check_stuck(tick, judge, image, slot, bounded):
    limit = 130000 if not bounded else 36000
    case = judge.Case("stuck", 0x5a, {slot: 10**7}, limit)
    trace, words, started, status = exchange(tick, case, image, stuck=True)
    check(started is not None, "never stretched requested pulse")
    elapsed = limit - started
    if bounded:
        check(len(words) == 1 and words[0][2] == bounded_i2c.TIMEOUT, "lost timeout")
        elapsed = words[0][0] - started
        check(1152 <= elapsed <= 1500 and not status & 1, "unbounded wait")
        check(all(row["p0"].chip == row["p1"].chip == "Z" for row in trace.ticks[words[0][0]+1:]),
              "timeout retained bus ownership")
    else:
        check(not words and status & 1 and elapsed >= 100000, "lost unbounded control")
    check(not tick(1, 126, 3) & 0xff00, "host STOP failed")
    for _ in range(5):
        check(not tick(0, 126, 3) & 0xff00, "driver resumed during hold")
    # Model external repair. No rst_n edge is allowed before this retry.
    for _ in range(5):
        tick(0, 127, 3)
    retry = judge.Case("retry", 0xa6, {})
    wave, received, _, _ = exchange(tick, retry, image, reset=False)
    judge.judge(retry, wave, received)
    return dict(slot=slot, clocks=elapsed, timeout=bounded, retry=received[0][2])


def rise_case(tick, judge, image, ohm, pf):
    # The original ownership oracle assumes a released SDA instantly reads
    # high. At STOP measure the physical rise and host timestamp separately.
    delay = rise_samples(ohm, pf)
    case = judge.Case("rise", 0x5a, {9: 960})
    trace, words, _, _ = exchange(tick, case, image, rise=delay)
    clk, sda = trace.levels("p0"), trace.levels("p1")
    stop = sda.rfind("01") + 1
    check(stop > delay and clk[stop] == "1", "missing STOP")
    check(all(t > stop for t, _, _ in words), "host reported before SDA rose")
    tail = trace.ticks[stop-delay:stop]
    check(trace.ticks[stop-delay-1]["p1"].chip == "0" and
          all(r["p1"].chip == "Z" and r["p1"].level == "0" and
              r["p1"].peers["peer"] == "Z" and r["p0"].level == "1" for r in tail),
          "wrong holder during STOP rise")
    # Grade the original digital STOP condition at the actual release. All
    # other observed samples, including all 38 SCL pulses, remain untouched.
    release = list(trace.ticks)
    for i in range(stop-delay, stop):
        release[i] = dict(release[i], p1=release[i]["p1"]._replace(level="1"))
    judge.judge(case, pins.Trace(case.wires, release, trace.clock_hz), words)
    ns = math.log(7/3) * ohm * pf / 1000
    return dict(ohm=ohm, pf=pf, samples=delay, rise_ns=round(ns, 2),
                meets_1000ns=ns <= 1000, host_after_stop=words[0][0] - stop)


def run():
    tick = simulator()
    report = {}
    for name in ("i2c", "swd", "bounded"):
        kind = "i2c" if name == "bounded" else name
        judge = play.load(kind, "judge")
        image = (bounded_i2c.image() if name == "bounded" else
                 asm.image(play.PINS, play.load(kind, "solution").program()))
        rows = []
        for i, case in enumerate(play.cases(kind, judge, True)):
            trace, words, _, _ = exchange(tick, case, image, i)
            judge.judge(case, trace, words)
            rows.append((case.name, words))
        report[name] = dict(passed=len(rows), trace_sha256=sha256(repr(rows).encode()).hexdigest(),
                            image_bytes=len(image), image_sha256=sha256(image).hexdigest())
        print(name, len(rows), "reactive cases passed", flush=True)
        if kind == "i2c":
            report[name]["stalls"] = [check_stuck(tick, judge, image, s, name == "bounded")
                                      for s in (2, 9, 37)]
    report["rise"] = [rise_case(tick, judge, image, r, c)
                      for r, c in [(2200, 50), (4700, 100), (10000, 400)]]
    (WORK / "i2c-bounded.bin").write_bytes(image)
    return report
