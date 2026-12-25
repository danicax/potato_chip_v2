"""I2C wire noise, with the 60 MHz threeway contract and the real V2 host.

The 1,538/2,440 historical result is the 150-clock held-out draw, NOT
the 22-clock spikes.py sweep. Hold the isolated/edge classification fixed
to the raw clean signals, even for the hypothetical external input filter.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import random
from struct import pack
import subprocess

from arch.firmware.quick_io import i2c
from arch.lanes import PACE
from arch.machine import KINDS
from chip.asm import image
from evals import pins
from evals.far import spikes
from evals.judges import Violation
from evals.threeway import cases, judge
from evals.threeway.common import CLOCK
from evals.threeway.i2c import WIRES
from .sim import RAM, ROOT, RTL

SEED = "held-out 2026-12-18"
HOLDOUT = "e2c1f646abc211619111ea5135800026139b9890:evals/far/filtered_holdout.py"
DRAIN = 120

# Only public pins cross the bench boundary. Read the actual connected wire
# before the edge, inject a receiver-only spike, then clock the resulting
# input. The peer and judge never see the injection. A filter with depth N
# passes a change on the Nth consecutive identical level, per line.
DRIVER = r"""
#include "Vtt_um_lanes.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <vector>
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    Vtt_um_lanes d;
    d.ena=1;
    auto tick = [&](int ui, int pads) {
        d.clk=0; d.ui_in=ui; d.uio_in=pads; d.eval();
        int host=d.uo_out;
        d.clk=1; d.eval();
        return host;
    };
    uint32_t head[5];
    while (fread(head, sizeof head, 1, stdin)==1) {
        unsigned len=head[0], n=head[1], depth=head[2], pace=head[3], drain=head[4];
        std::vector<uint8_t> img(len), peer(n), line(n), reads;
        if (fread(img.data(),1,len,stdin)!=len || fread(peer.data(),1,n,stdin)!=n) return 2;
        d.rst_n=0;
        for (int t=0;t<4;t++) tick(0,3);
        d.rst_n=1; tick(0,3); tick(16,3);
        for (auto b:img) tick(b,131);
        tick(2,3);
        unsigned filtered=3, count[2]={};
        for (unsigned t=0;t<n;t++) {
            unsigned oe=d.uio_oe, val=d.uio_out & oe;
            if (oe & ~3U) return 3;
            unsigned wire=(peer[t]&3) & (~oe | val);
            unsigned raw=wire ^ (peer[t]>>2);
            for (unsigned p=0;p<2;p++) {
                if (((filtered^raw)>>p)&1) {
                    if (++count[p]>=depth) {filtered^=1<<p; count[p]=0;}
                } else count[p]=0;
            }
            line[t]=(peer[t]&3) | (oe<<2) | (val<<4) | (wire<<6);
            bool read=t%pace==0;
            int byte=tick(read ? 0x60 : 0,filtered);
            if (read) reads.push_back(byte);
        }
        for (unsigned t=0;t<drain;t++) reads.push_back(tick(0x60,3));
        for (unsigned g=0;g<3;g++) reads.push_back(tick(0x70+g,3));
        if (fwrite(line.data(),1,n,stdout)!=n ||
            fwrite(reads.data(),1,reads.size(),stdout)!=reads.size()) return 4;
    }
    d.final();
    return ferror(stdin) || ferror(stdout);
}
"""


def build():
    key = sha256(DRIVER.encode() + b"".join(f.read_bytes() for f in (*RTL, RAM))).hexdigest()
    work = ROOT / "build" / "noise" / key[:16]
    work.mkdir(parents=True, exist_ok=True)
    exe = work / "Vtt_um_lanes"
    if not exe.exists():
        (work / "driver.cpp").write_text(DRIVER)
        with (work / "compile.log").open("w") as log:
            cmd = ["verilator", "--cc", "--exe", "--build", "-j", "2", "--Mdir", str(work),
                   "--top-module", "tt_um_lanes", "-Wno-fatal", "-GVARIANT=3", "-GGROUPS=3",
                   *map(str, RTL), str(RAM), str(work / "driver.cpp")]
            if subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT).returncode:
                raise RuntimeError((work / "compile.log").read_text()[-2000:])
    return exe


def draws(cpb):
    if cpb == 22:
        yield from spikes.work("i2c", 22)
    elif cpb == 150:
        rng = random.Random(SEED)
        for n, _ in enumerate(list(cases("i2c", 150, 91, 4))[::9]):
            for pin in ("scl", "sda"):
                for width in (1, 2, 3):
                    for _ in range(8):
                        yield "i2c", 150, n, (pin, rng.random(), width)
    else:
        raise ValueError("only the original 22 and 150 clock I2C draws are defined")


def encoded(case):
    out = bytearray()
    for end, levels in case.runs:
        value = (levels[0] == "Z") | ((levels[1] == "Z") << 1)
        out.extend(bytes([value]) * (end - len(out)))
    return bytes(out)


def spike_positions(cpb, clean):
    """Use the unmodified clean wire surrounding each proposed spike."""
    for _, _, n, (pin, where, width) in draws(cpb):
        wire = clean[n*9]
        at = 1 + int(where * (len(wire) - width - 2))
        mask = 1 << (pin == "sda")
        alone = len({x & (mask << 6) for x in wire[at-1:at+width+1]}) == 1
        yield n*9, pin, at, width, "alone" if alone else "edge"


def stimulus(peer, pin, at, width):
    if not width:
        return peer
    if not 1 <= at < len(peer)-width or not 1 <= width <= 3 or pin not in WIRES:
        raise ValueError("spike outside the captured wire")
    flag = 4 << (pin == "sda")
    return peer[:at] + bytes(v | flag for v in peer[at:at+width]) + peer[at+width:]


def replay(exe, img, signals, depth):
    """One process per batch. Reset and reload every independent conversation."""
    if depth not in (1, 4):
        raise ValueError("expected raw or four-sample input")
    request = b"".join(pack("<5I", len(img), len(sig), depth, PACE, DRAIN) + img + sig
                       for sig in signals)
    raw = subprocess.run([exe], input=request, stdout=subprocess.PIPE, check=True,
                         timeout=240).stdout
    pos = 0
    for sig in signals:
        end = pos + len(sig)
        stop = end + (len(sig) + PACE - 1)//PACE + DRAIN + 3
        if stop > len(raw):
            raise ValueError("short I2C capture")
        yield raw[pos:end], raw[end:stop-3], raw[stop-3:stop]
        pos = stop
    if pos != len(raw):
        raise ValueError("trailing bytes in I2C capture")


def sample(code):
    chip = {p: "Z" if not (code & (4 << i)) else str(code >> (4+i) & 1)
            for i, p in enumerate(WIRES)}
    peer = {p: "Z" if code & (1 << i) else "0" for i, p in enumerate(WIRES)}
    return pins.sample(WIRES, chip, {"peer": peer})


TICKS = [sample(i) for i in range(64)]


def decode(reads, limit):
    records = []
    it = iter(reads)
    for head in it:
        if not head:
            continue
        if head & 0x80 or not head & 0x70 or (head & 15) not in (0, 4):
            raise ValueError(f"unexpected record header {head:#x}")
        try:
            t = next(it) | next(it) << 8
            value = next(it) | next(it) << 8
        except StopIteration as e:
            raise ValueError("truncated I2C record") from e
        if t < limit:
            records.append((t, (head >> 2) & 3, KINDS[(head >> 4) - 1], value))
    # The ordinary S13 judge sees issue order, with group 0 first in a tie.
    return [(t, kind, v) for t, group, kind, v in sorted(records)]


def verdict(case, line, reads):
    trace = pins.Trace(WIRES, [TICKS[b & 63] for b in line], CLOCK)
    try:
        judge(case, trace, decode(reads, case.limit))
    except Violation as exc:
        return exc.rule
    return None


def summarize(results):
    failed = Counter(rule for _, rule, _ in results if rule)
    return dict(total=len(results), passed=len(results)-sum(failed.values()),
                failed=sum(failed.values()), violations=dict(sorted(failed.items())),
                diagnostic_flags=sum(any(x & 0x1c for x in flag) for _, _, flag in results),
                examples=[dict(case=name, rule=rule) for name, rule, _ in results if rule][:3])


def suite(exe, cpb):
    pool = list(cases("i2c", cpb, 91, 4))
    peers = [encoded(case) for case in pool]
    img = image(tuple(WIRES), i2c(cpb))
    report = dict(clocks_per_bit=cpb, seed=SEED if cpb == 150 else "i2c22",
                  firmware_sha256=sha256(img).hexdigest(), clean_scripts=len(pool),
                  spike_scripts=len(pool[::9]))
    groups = {}
    for depth, name in ((1, "raw"), (4, "external_filter")):
        nominal = list(replay(exe, img, peers, depth))
        clean = [(c.name, verdict(c, line, reads), status)
                 for c, (line, reads, status) in zip(pool, nominal)]
        if depth == 1:
            positions = list(spike_positions(cpb, [line for line, _, _ in nominal]))
            report["draws_sha256"] = sha256(json.dumps(positions).encode()).hexdigest()
        rows = []
        for first in range(0, len(positions), 96):
            block = positions[first:first+96]
            signals = [stimulus(peers[i], pin, at, width) for i, pin, at, width, _ in block]
            for trial, (line, reads, status) in zip(block, replay(exe, img, signals, depth)):
                i, pin, at, width, kind = trial
                rule = verdict(pool[i], line, reads)
                label = f"{pool[i].name} {pin} at {at} for {width}"
                rows.append((label, rule, status))
        if len(rows) != len(positions) or len(clean) != len(pool):
            raise ValueError("incomplete I2C sweep")
        groups[name] = dict(clean=summarize(clean), samples_required=depth)
        for kind in ("alone", "edge"):
            subset = [r for pos, r in zip(positions, rows) if pos[-1] == kind]
            stats = summarize(subset)
            stats["by_wire_width"] = {}
            for pin in WIRES:
                for width in (1, 2, 3):
                    part = [r for pos, r in zip(positions, rows)
                            if (pos[1], pos[3], pos[-1]) == (pin, width, kind)]
                    stats["by_wire_width"][f"{pin}-{width}"] = dict(
                        total=len(part), failed=sum(bool(r[1]) for r in part))
            groups[name][kind] = stats
        print(cpb, name, {k: (groups[name][k]["failed"], groups[name][k]["total"])
                          for k in ("clean", "alone", "edge")}, flush=True)
    report.update(groups)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    exe = build()
    sources = [*RTL, RAM, Path(__file__), Path(spikes.__file__)]
    report = dict(level="integrated V2 RTL with legacy I2C lane program", hz=CLOCK,
                  host_read_period=PACE, holdout_source=HOLDOUT,
                  conditions="All 465 scripts. Every ninth script receives 8 positions per wire and width. "
                             "Clean raw wires define isolated and edge subsets for both experiments. "
                             "The four-sample filter is external testbench logic, absent from the DUT. "
                             "No analog or post-route timing claim.",
                  reference_model=dict(clocks_per_bit=150, isolated=2440, failed=1538),
                  sources={str(f.relative_to(ROOT)): sha256(f.read_bytes()).hexdigest() for f in sources},
                  suites=[suite(exe, cpb) for cpb in (22, 150)])
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    main()
