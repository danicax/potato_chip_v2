"""Replay application pin and host traces on the exported S13 gates.

Two-state, no annotated delays. The cases are graded before gate replay.
Matching a failing trace reproduces that failure and earns no extra pass.
"""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from struct import Struct
import tarfile

from arch.lanes import Lanes, PACE
from chip import cosim
from chip.asm import image
from evals.judges import Violation
from review.automatic48.gates import REFERENCE, load, need, sha, sim
from review.three.pin_contract import DATA, ON, READ, RESET
from . import cases
from .compare import verified
from .contract import HZ, Trace, judge
from .flags import explicit_flags
from .parallel import program
from .run import save

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evals/lab/evidence"
WORK = ROOT / "build/firmware-gates"
PACK = Struct("<IBBBB").pack


def encode(stimulus, code):
    """Drive the peer in closed loop, recording pre-edge reads and post-edge outputs."""
    names = stimulus["pins"]
    # Mirror chip/tests/bench.sv, including pre-start pin levels. Several
    # workloads have a low trigger, MOSI or clock before firmware launch.
    pads = 127
    for i, p in enumerate(names):
        events = stimulus["inputs"][p]
        if events and events[0] == (0, "0"):
            pads &= ~(1 << i)
    startup = [RESET["reset"]] * 3 + [ON, ON | 0x10]
    startup.extend(ON | DATA | b for b in image(cosim.PINS, cosim.rename(code, names)))
    startup.extend([ON, ON, ON, ON | 2])
    buf = bytearray()
    for word in startup:
        buf += PACK(word | pads << 8, False, 0, 0, 0)
    m = Lanes(names, most=4, together=True)
    out = m.load(code)
    m.manual = True
    changes = {p: [] for p in names}
    prev = dict.fromkeys(names, "Z")
    peer = prev.copy()
    events = defaultdict(list)
    for p, seq in stimulus["inputs"].items():
        for t, v in seq:
            events[t].append((p, v))
    reads = 0
    clocks = stimulus["clocks"]

    def step(levels, pads, read):
        nonlocal reads, out
        byte = m.read() if read else 0
        reads += read
        m.drive(levels)
        out = m.step(1)
        enable = drive = 0
        for i, p in enumerate(names):
            if out[p] != "Z":
                enable |= 1 << i
                drive |= int(out[p]) << i
        buf.extend(PACK(ON | pads << 8 | (READ if read else 0), read, byte, enable, drive))

    for t in range(clocks):
        levels = {}
        pads = 127
        for p, v in events.get(t, ()):
            peer[p] = v
        for i, p in enumerate(names):
            if out[p] != prev[p]:
                changes[p].append((t, out[p]))
            low = "0" in (peer[p], out[p])
            levels[p] = "0" if low else "1"
            if low:
                pads &= ~(1 << i)
        prev = out
        step(levels, pads, t % PACE == 0)

    trace = Trace(clocks, changes, list(m.host), any(c.late for c in m.contexts),
                  m.full is not None, bool(m.faults))
    # As in chip.cosim, keep the last sampled levels during the host drain.
    for _ in range(cosim.DRAIN - 1):
        if not any(m.queues):
            break
        step(levels, pads, True)
    need(not any(m.queues), "unfinished host read")
    step(levels, pads, True)
    return trace, buf, reads


def vectors(path):
    rows, suites, controls = [], {}, {}
    with path.open("wb") as stream:
        for key, pool in (("combined", list(cases())), ("flags", list(explicit_flags()))):
            report = load(EVIDENCE / (key + ".json"))
            verified(report, pool)
            need(report["level"] == "RTL replay" and report["design"] == "evals.lab.parallel", key)
            expected = {e["case"]: e for e in report["cases"]}
            start, passed = stream.tell() // 8, 0
            for c in pool:
                trace, buf, reads = encode(c.stimulus(), program(c.profile))
                ref = expected[c.name]
                try:
                    margin = judge(c, trace)
                except Violation as exc:
                    need((ref["status"], ref.get("rule"), ref.get("detail")) ==
                         ("fail", exc.rule, str(exc)), c.name)
                else:
                    need(ref["status"] == "pass" and margin == ref["margin"], c.name)
                    passed += 1
                at = stream.tell() // 8
                rows.append((at, key, c.name, reads))
                if len(controls) < 3:
                    controls.setdefault("enable", (at + 1, 6, 1))
                    for i in range(0, len(buf), 8):
                        if buf[i+4] and buf[i+5]:
                            controls.setdefault("host", (at + i//8, 5, 1))
                        en = buf[i+6]
                        if en:
                            controls.setdefault("drive", (at + i//8, 7, en & -en))
                        if len(controls) == 3:
                            break
                stream.write(buf)
                if len(rows) % 25 == 0:
                    print("encoded", len(rows), c.name, stream.tell() // 8, flush=True)
            suites[key] = dict(workload=report["workload"], cases=len(pool), passed=passed,
                               clocks=stream.tell() // 8 - start)
    return rows, suites, controls


def main():
    WORK.mkdir(exist_ok=True, parents=True)
    output = WORK / "report.json"
    save(output, dict(complete=False))
    net = WORK / "tt_um_lanes.nl.v"
    with tarfile.open(ROOT / "layout/S13/S13.tar.xz") as archive:
        net.write_bytes(archive.extractfile(net.name).read())
    ref = load(REFERENCE / "full48.json")
    hashes = dict(netlist=sha(net), library=sha(sim.LIB), memory=sha(sim.MEM),
                  driver=sha(sim.HERE / "check_pins.cpp"))
    need(all(ref[k] == v for k, v in hashes.items()), "gate input hash mismatch")
    sim.DIR, sim.OUT, sim.EXE = WORK, REFERENCE, WORK / "obj_dir" / ("V" + sim.TOP)
    path = WORK / "vectors.bin"
    with ThreadPoolExecutor(max_workers=1) as pool:
        compiler = pool.submit(sim.compile_gates, net)
        rows, suites, controls = vectors(path)
        compiler.result()
    need(set(controls) == {"enable", "drive", "host"}, "missing negative controls")
    damaged = WORK / "bad.bin"
    for field, (n, col, bit) in controls.items():
        with path.open("rb") as f:
            bad = bytearray(f.read((n + 1) * 8))
        bad[n * 8 + col] ^= bit
        damaged.write_bytes(bad)
        result = sim.run(damaged)
        need(result.returncode == 3 and result.stdout.split()[:2] == [field, str(n)],
             ("missed control", field, result.stdout[-250:]))
    damaged.write_bytes(bad[:-1])
    need(sim.run(damaged).returncode == 2, "accepted partial record")
    clocks, reads = path.stat().st_size // 8, sum(row[3] for row in rows)
    print("replaying", len(rows), clocks, reads, flush=True)
    result = sim.run(path)
    if result.returncode == 3:
        at = int(result.stdout.split()[1])
        print("failed case", max(row for row in rows if row[0] <= at))
    need(result.returncode == 0 and result.stdout.strip() == f"done {clocks} {reads} {3 * len(rows)}",
         (result.stdout[-250:], result.stderr[-250:]))
    save(output, dict(complete=True, **hashes, stimulus=sha(path), clocks=clocks, reads=reads,
                      hz=HZ, resets=3 * len(rows), suites=suites, controls=controls, truncationRejected=True,
                      twoState=True, delayAnnotation=False))
    print(result.stdout.strip())


if __name__ == "__main__":
    main()
