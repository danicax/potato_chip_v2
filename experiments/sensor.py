"""Receiver-only glitches on real 48 MHz applications. One firmware image at a time."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess

from evals.lab import contract, flags, sensor
from evals.lab.parallel import program
from v2 import noise as n, physical as p
from v2.report import need

HERE = Path(__file__).resolve().parent
FILTER = HERE / "filter.sv"
WORK = p.ROOT / "build/sensor"
PINS = tuple(n.WIRES)


def filtered(text):
    # Keep both synchronizer stages. The new logic sees only the second stage.
    text = p.once(text, "meta, sensed, earlier, level, enable", "meta, synced, earlier, level, enable")
    text = p.once(text, "sensed <= meta;", "synced <= meta;")
    text = p.once(text, "nothing but sensed may listen", "nothing but synced may listen")
    # The declaration must precede moved, the configuration block needs payload.
    decl, body = FILTER.read_text().split("    always @")
    marker = "    wire [PINS-1:0] moved"
    text = p.once(text, marker, decl + marker)
    marker = "    wire profile_ok ="
    return p.once(text, marker, "    always @" + body + marker)


def build():
    src = filtered(p.fixed_rtl("extended", 3))
    key = sha256((n.DRIVER + src).encode() + n.RAM.read_bytes()).hexdigest()
    work = WORK / key[:16]
    work.mkdir(parents=True, exist_ok=True)
    (work / "project.sv").write_text(src)
    (work / "driver.cpp").write_text(n.DRIVER)
    exe = work / "Vtt_um_lanes"
    if not exe.exists():
        with (work / "build.log").open("w") as log:
            subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "3", "--Mdir", str(work),
                            "-DSIM", "-Wno-fatal", "--top-module", p.TOP, str(work / "project.sv"),
                            str(n.RAM), str(work / "driver.cpp")], check=True, stdout=log, stderr=log)
    return exe


def encode(case):
    need(case.pins == PINS and not case.records, "wrong sensor contract")
    peer = bytearray([3]) * case.clocks
    for bit, pin in enumerate(PINS):
        seq = case.inputs[pin] + [(case.clocks, "Z")]
        for (start, drive), (stop, _) in zip(seq, seq[1:]):
            need(drive in ("Z", "0"), "push-pull controller")
            if drive == "0":
                for i in range(start, stop):
                    peer[i] &= ~(1 << bit)
    return bytes(peer)


def corpus():
    explicit = {c.name: c for c in flags.explicit_flags()}
    for c in sensor.sensor_cases():
        if c.family == "sensor":
            yield explicit.get(c.name, c)


def trials(clean, name):
    # Keep the clean unfiltered wire as the only reference for choosing sites.
    rng = random.Random("v2-sensor-1/" + name)
    for bit, pin in enumerate(PINS):
        values = clean.translate(bytes((b >> (6 + bit)) & 1 for b in range(256)))
        transitions = [i for i in range(16, len(values)-16) if values[i] != values[i-1]]
        for width in range(1, 5):
            seen = set()
            for _ in range(2000):
                pos = rng.randrange(16, len(values)-16)
                if pos in seen or len(set(values[pos-6:pos+width+6])) > 1:
                    continue
                yield pin, pos, width, "stable"
                seen.add(pos)
                if len(seen) == 6:
                    break
            need(len(seen) == 6, "insufficient stable sites")
            for offset, edge in zip((-2, -1, 0, 1, 2, 3), rng.sample(transitions, 6)):
                yield pin, edge + offset, width, "edge"


def inject(peer, pin, pos, width):
    # Include a fourth clock as a positive control at the filter threshold.
    if width == 4:
        return n.stimulus(n.stimulus(peer, pin, pos, 3), pin, pos + 3, 1)
    return n.stimulus(peer, pin, pos, width)


def judge(case, capture):
    line, reads, status = capture
    need(len(line) == case.clocks and len(status) == 3, "truncated sensor capture")
    drives = {}
    for bit, pin in enumerate(PINS):
        levels = line.translate(bytes((1 + ((b >> (4+bit)) & 1)) if b & (4 << bit) else 0 for b in range(256)))
        changes = []
        previous = 0
        for i, level in enumerate(levels):
            if level != previous:
                changes.append((i, "Z01"[level]))
                previous = level
        drives[pin] = changes
    diag = [any(v & mask for v in status) for mask in (8, 4, 16)]
    trace = contract.Trace(len(line), drives, n.decode(reads, case.clocks), *diag)
    try:
        return None, contract.judge(case, trace)
    except n.Violation as exc:
        return exc.rule, None


def measure():
    exe, base = build(), n.build()
    counts, failures, examples, margins = Counter(), Counter(), [], []
    cases = []
    for case in corpus():
        peer = encode(case)
        img = n.image(case.pins, program(case.profile))
        need(img[:3] == bytes((32, 0, 1)) and img[5] < 64, "expected three groups")
        on = img[:5] + bytes([img[5] | 128]) + img[6:]
        clean = next(n.replay(base, img, [peer], 1))
        sites = list(trials(clean[0], case.name))
        signals = [peer] + [inject(peer, pin, pos, width) for pin, pos, width, _ in sites]
        control = list(n.replay(base, img, signals, 1))
        bypass = list(n.replay(exe, img, signals, 1))
        need(control == bypass and control[0] == clean, "filter bypass changed the trace")
        active = list(n.replay(exe, on, signals, 1))
        need(len(control) == len(active) == 97, "missing stimulus")
        for design, results in (("extended", control), ("filter", active)):
            for (pin, pos, width, location), captured in zip([("-", 0, 0, "clean")] + sites, results):
                error, margin = judge(case, captured)
                key = f"{design}/{location}/{width}"
                counts[key] += 1
                if error:
                    failures[key] += 1
                    if failures[key] <= 2:
                        examples.append(dict(test=key, case=case.name, pin=pin, clock=pos, rule=error))
                if not width:
                    need(not error, "clean regression " + case.name)
                    margins.append((design, margin))
        cases.append(dict(name=case.name, image_sha256=sha256(img).hexdigest(), clocks=case.clocks,
                          peer_sha256=sha256(peer).hexdigest(), sites_sha256=sha256(json.dumps(sites).encode()).hexdigest()))
        print(case.name, flush=True)
    need(len(cases) == 20 and len({row["name"] for row in cases}) == 20, "missing sensor image")
    sources = [*n.RTL, n.RAM, Path(n.__file__), FILTER, Path(__file__), Path(sensor.__file__),
               Path(contract.__file__), Path(flags.__file__), Path(p.__file__)]
    return dict(level="closed-loop RTL at digital pins, no analog delays", hz=contract.HZ,
                sources={str(f.relative_to(p.ROOT)): p.digest(f) for f in sources},
                rtl_sha256=p.digest(exe.parent / "project.sv"), bypass_identical=sum(counts.values())//2,
                cases=cases, minimum_clean_margin={d:min(m for k,m in margins if k==d) for d in ("extended","filter")},
                counts={k:dict(total=v, failed=failures[k]) for k,v in sorted(counts.items())}, examples=examples)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--output", type=Path, default=WORK/"sensor.json")
    args = parser.parse_args()
    result = measure()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(result["counts"], result["minimum_clean_margin"])
