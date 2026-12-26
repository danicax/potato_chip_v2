"""Full digital propagation replay of the post-fill checkpoint 10 netlist."""
from argparse import ArgumentParser
import gzip
from hashlib import sha256
from pathlib import Path
import subprocess

from experiments import registered_oe as oe
from physical import annotate
from physical import checkpoint_release
from v2 import io_regression as reg, pin_judge
from v2.bench import Wire
from v2.builder import example
from v2.sim import ROOT, RAM
from v2.physical import digest

WORK = ROOT / "build/timed"
BENCH = ROOT / "tests/timed_gate.sv"
STORE = ROOT / "release/timing"
CELLS = [WORK / ("sg13cmos5l_" + name + ".v") for name in ("udp", "stdcell")]
RECORD = ROOT / "evidence/timed-gls.json"
JOINT = ROOT / "evidence/joint-final.json"
check = oe.require


def vectors():
    w = Wire(example("mixed", lanes=4, earliest_capture=12))
    for phase in range(4):
        w.send(0x12, 0xb7, 12, phase=phase, period=12)
        w.send(0x82, 0xbb, 12, phase=phase, period=12)
    pins, status = next(reg.transactions([w]))
    latency = w.judge(pins, status)
    check(latency == [3,9,3,8,3,7,3,10], "unexpected firmware timings")
    cases = [w]
    # Deselect on each side of mailbox acceptance. Wait for the delayed TX
    # to drain, then issue a different SRAM-backed request on the same image.
    for offset in (1, 3, 5):
        w = Wire(example("mixed"))
        w.send(0x82, 0xbb, 16, phase=3, period=12)
        last_bit = w.transactions.pop().start
        cut = last_bit + offset
        del w.stream[3*cut:]
        w.tick(n=16)
        retry = w.t
        w.send(0x81, 114, 16, phase=2, period=12)
        pins, status = next(reg.transactions([w]))
        tr, = w.transactions
        check(any(s & 4 for s in status[cut:retry]), "abort missed pending request")
        check(not any(mask for _, mask in pins[cut:retry]), "aborted command drove pins")
        check(status[retry-1] & 0x40 and not status[retry-1] & 4, "did not drain")
        check(pin_judge.check(pins, tr.start, tr.captures, tr.end, 114) == 7, "bad retry")
        cases.append(w)
    for mode in ("stop", "reset", "disable"):
        for offset in (98, 108):
            w, cut, invalid, boot = reg.interrupt_case(mode, offset, False)
            pins, status = next(reg.transactions([w]))
            check((status[cut-1] & 4) if offset == 98 else pins[cut][1], "bad interrupt point")
            check(not any(mask for _, mask in pins[cut+1:boot+12]), "drive after interrupt")
            check(not status[invalid] & 1 and status[boot+11] == 3, "restart resurrected image")
            tr, = w.transactions
            check(pin_judge.check(pins,tr.start,tr.captures,tr.end,0x24,6,True) == 3, "bad reload")
            cases.append(w)
    stream = b"".join(w.stream for w in cases)
    return stream, reg.observe(stream)


def prepare(work, stream):
    with (work/"input").open("w") as out:
        for ui, uio, ctl in zip(stream[::3],stream[1::3],stream[2::3]):
            out.write(f"{ctl:02x}{uio:02x}{ui:02x}\n")


def execute(work):
    with (work/"compile.log").open("w") as out:
        subprocess.run(["iverilog", "-g2012", "-gspecify", "-s", "timed_gate", "-o", "run",
                        *CELLS, RAM, "timed.sv", BENCH], cwd=work, check=True, timeout=360,
                       stdout=out, stderr=subprocess.STDOUT)
    with (work/"run.log").open("w") as out:
        subprocess.run(["vvp", "run"], cwd=work, stdout=out, stderr=subprocess.STDOUT,
                       check=True, timeout=1200)


TRIALS = (("slow",2), ("typ",1), ("fast",0))


def arrivals(joint, corner, column):
    tag = ("min","typ","max")[column]
    (entry,) = [times for row,times in zip(joint["waveforms"]["rows"], joint["arrivals_ps"])
                if row["corner"].startswith(corner+"_") and row["column"] == tag]
    return entry


def transitions(ref, times):
    """Predict raw transitions from RTL and the independently summed clock/output paths."""
    for i in range(2, len(ref)//3 - 1):
        before, after = list(ref[3*i:3*i+2]), ref[3*i+3:3*i+5]
        changes = {}
        for index, signal in enumerate(("out","oe")):
            for pin in range(8):
                if (before[index] ^ after[index]) >> pin & 1:
                    ps = times[f"uio_{signal}[{pin}]"][0 if after[index] >> pin & 1 else 1]
                    changes.setdefault(ps, []).append((index,pin))
        for ps, pins in sorted(changes.items()):
            for index, pin in pins:
                before[index] ^= 1 << pin
            yield i, ps, *before


def grade(stream, ref, samples, events, times):
    n = len(stream)//3
    check(len(ref) == len(stream) and len(samples) == n, "truncated capture")
    reads = 0
    for i, sample in enumerate(samples):
        data, oe_bits, host = sample.split()
        a = i * 3
        value, mask, status = ref[a:a+3]
        if i:
            check((data,oe_bits) == (f"{value & mask:08b}",f"{mask:08b}"), f"pin mismatch {i}")
        if stream[a] == 0x77 and stream[a+1] < 128:
            check(host == f"{status:08b}", f"host mismatch {i}")
            reads += 1
    observed = []
    for line in events:
        clock, at, val, enable = line.split()
        if int(clock) == 0:
            continue  # uninitialized until the first reset edge settles
        if int(clock) == 1:
            check(enable == "00000000", "drive before start")
            continue  # undriven data settles to known bits on the second edge
        observed.append((int(clock),int(at),int(val,2),int(enable,2)))
    expected = list(transitions(ref, times))
    check(observed == expected, "unexpected between-edge transition, missing delay, or truncated event file")
    check(reads and len(expected) and min(row[1] for row in expected) > 0, "vacuous replay")
    return dict(clocks=n, reads=reads, events=len(observed), last_event_ps=max(e[1] for e in observed),
                sample_sha256=sha256("\n".join(samples[1:]).encode()).hexdigest(),
                event_sha256=sha256(repr(observed).encode()).hexdigest())


def sources():
    return {str(p.relative_to(ROOT)):digest(p) for p in (
        Path(__file__),Path(annotate.__file__),BENCH,RAM,JOINT,ROOT/"v2/bench.py",
        ROOT/"v2/pin_judge.py",ROOT/"v2/builder.py",ROOT/"v2/io_regression.py",
        ROOT/"evidence/gate-matrix.json",*sorted(STORE.glob("*.gz")))}


def validate(report):
    joint = oe.read(JOINT)
    check(report["inputs"] == sources() and report["rtl"] == sha256(oe.design().encode()).hexdigest()
          == joint["route"]["variant"]["rtl_sha256"], "stale propagation report")
    check(len(report["runs"]) == len(TRIALS) and report["timing_checks"] is False, "scope mismatch")
    check(report["stimulus_sha256"] == sha256(vectors()[0]).hexdigest(), "changed stimuli")
    check(400 <= report["delayed_sram_first_mismatch"] < 540, "lost SRAM delay control")
    for r,(corner, column) in zip(report["runs"], TRIALS):
        check(r["corner"] == corner and r["column"] == column and
              r["sdf_sha256"] == next(v for k,v in joint["sdf"].items() if k.startswith(corner+"_"))
              and r["net_sha256"] == joint["route"]["hashes"]["nl"], "wrong netlist/delay corner")
        check((r["cells"],r["interconnect"],r["iopaths"],r["flops"],r["memory_bits"]) ==
              (36343,77429,110768,3089,96) and r["nonzero_wires"] > 50000, "incomplete annotation")
        check(r["clocks"] == 7389 and r["reads"] > 6000 and r["events"] == 110
              and 0 < r["last_event_ps"] < 10416, "incomplete trace")
    check(len({r["event_sha256"] for r in report["runs"]}) == 3
          and len({r["sample_sha256"] for r in report["runs"]}) == 1, "wrong cross-corner traces")


def unpack(src, dest, expected):
    data = gzip.decompress(src.read_bytes())
    check(sha256(data).hexdigest() == expected, "digest mismatch " + src.name)
    dest.write_bytes(data)


def fault_control(work, stream, ref):
    folder = work/"fault"
    folder.mkdir(exist_ok=True)
    prepare(folder, stream[:3*540])
    with (folder/"run.log").open("w") as log:
        subprocess.run(["vvp", "../run", "+ram_fault"], stdout=log, stderr=subprocess.STDOUT,
                       cwd=folder, timeout=150, check=True)
    samples = (folder/"out").read_text().splitlines()
    check(len(samples) == 540, "short mutant")
    differences = []
    for i in range(1,540):
        data, mask, _ = samples[i].split()
        v, m = ref[3*i:3*i+2]
        if data != f"{v & m:08b}" or mask != f"{m:08b}":
            differences.append(i)
    check(differences and differences[0] >= 400, "missing SRAM timing control or damaged local path")
    return differences[0]


def run():
    WORK.mkdir(parents=True, exist_ok=True)
    oe.save(WORK/"report.json", {"complete":False})
    joint = oe.read(JOINT)
    models = oe.read(ROOT/"evidence/gate-matrix.json")["cell_models"]
    for model in CELLS:
        unpack(STORE/(model.name+".gz"), model, models[model.name])
    net = WORK/"tt_um_lanes.nl.v"
    unpack(checkpoint_release.STORE/(net.name+".gz"), net, joint["route"]["hashes"]["nl"])
    check(digest(net) == joint["route"]["hashes"]["nl"], "wrong layout")
    stream, ref = vectors()
    report = dict(inputs=sources(), rtl=sha256(oe.design().encode()).hexdigest(),
                  timing_checks=False, stimulus_sha256=sha256(stream).hexdigest(), runs=[])
    for corner, column in TRIALS:
        work = WORK/corner
        work.mkdir(exist_ok=True, parents=True)
        key, = [k for k in joint["sdf"] if k.startswith(corner+"_")]
        sdf = work/"chip.sdf"
        unpack(STORE/(key+".sdf.gz"), sdf, joint["sdf"][key])
        data = annotate.emit(net, sdf, column, work)
        prepare(work, stream)
        execute(work)
        result = grade(stream,ref,(work/"out").read_text().splitlines(),
                       (work/"events").read_text().splitlines(),arrivals(joint,corner,column))
        if corner == "slow":
            report["delayed_sram_first_mismatch"] = fault_control(work, stream, ref)
        print(corner, result, flush=True)
        report["runs"].append(dict(corner=corner,column=column,**data,**result))
    validate(report)
    oe.save(WORK/"report.json", report)
    return report


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = run()
    if args.check:
        check(result == oe.read(RECORD), "replay changed, inspect build/timed/report.json")
