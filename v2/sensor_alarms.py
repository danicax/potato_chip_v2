"""Run the frozen foreign-address traffic with every explicit alarm state."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import subprocess

from chip import asm, cosim
from evals.judges import Violation
from evals.lab.contract import Trace, judge
from evals.lab.parallel import program
from evals.lab.sensor import Controller, from_bus, request, sensor_cases
from experiments import registered_oe as oe
from physical import release
from v2.physical import ROOT, digest
from v2.qualify import model_inputs

BENCH = ROOT/"tests/sensor_bus.sv"
WORK = ROOT/"build/alarms"
FLAGS = (7, 0, 5, 2, 6, 1, 4, 3)
BITS = range(7)
check = oe.require


def image(profile):
    return asm.image(cosim.PINS, cosim.rename(program(profile), ("scl", "sda")))


def reference(bit, flags):
    bus = Controller(120, "sensor", 320)
    request(bus, 0x18 ^ (1 << bit), nack="write")
    request(bus, 0x18, 5, 401 | (flags << 13))
    return from_bus(bus.case, "sensor", f"foreign-{bit}", f"sensor/401/{flags}")


def vectors():
    frozen = {c.name: c for c in sensor_cases() if c.name.startswith("foreign-")}
    check(len(frozen) == 7 and image("sensor/401") == image("sensor/401/7"), "changed implicit flags")
    # Only the initial power-up uses reset. Reprogram between sets, then
    # issue all seven address probes on the same live target without reload.
    stream = [0x7f00]*3
    trials, probes = [], []
    for flags in FLAGS:
        data = image(f"sensor/401/{flags}")
        stream.extend((0x17f01, 0x17f10))
        stream.extend(0x1ff00 | byte for byte in data)
        stream.extend((0x17f00,)*3 + (0x17f02,))
        for bit in BITS:
            case = reference(bit, flags)
            base = frozen[case.name]
            check(base.profile == "sensor/401" and base.stimulus() == case.stimulus()
                  and (base.outputs == case.outputs) == (flags == 0), "changed frozen contract")
            trials.append((flags, bit, len(stream), case, base))
            pads = 127
            events = {p: dict(changes) for p, changes in base.inputs.items()}
            for t in range(base.clocks):
                for i, p in enumerate(base.pins):
                    if t in events[p]:
                        pads = pads & ~(1 << i) if events[p][t] == "0" else pads | (1 << i)
                stream.append(0x10000 | pads << 8)
            for port in (0, 1, 7):
                probes.append((len(stream), 0 if port == 7 else 3))
                stream.append(0x17f70 | port)
    payload = "".join(f"{v:05x}\n" for v in stream).encode()
    return payload, trials, probes


def simulate(folder, payload, net=None):
    folder.mkdir(parents=True, exist_ok=True)
    (folder/"controller.hex").write_bytes(payload)
    if net is None:
        (folder/"project.sv").write_text(oe.design())
        sources = ["-DSIM", "project.sv"]
    else:
        sources = [*release.CELLS, net]
    with (folder/"build.log").open("w") as log:
        subprocess.run(["iverilog", "-g2012", "-s", "sensor_bus", "-o", "bus", *sources,
                        BENCH, release.RAM], cwd=folder, stdout=log, stderr=subprocess.STDOUT,
                       timeout=240, check=True)
    subprocess.run(["vvp", "bus"], cwd=folder, timeout=1500, check=True)
    return (folder/"samples").read_text().splitlines()


def observe(case, samples):
    """Check transitions even when the controller masks a low. Decode the
    actual bus separately at SCL rises, including both controller ACK slots.
    """
    check(len(samples) == case.clocks, "missing SDA samples")
    edges, last = [], "0"
    for t, sample in enumerate(samples):
        check(sample in ("0 1 -", "0 0 -", "1 0 -"), "ambiguous or impossible drive")
        if sample[0] != last:
            last = sample[0]
            edges.append((t, "0" if last == "1" else "Z"))
    trace = Trace(case.clocks, {"sda": edges, "scl": []}, [])
    margin = judge(case, trace)
    bus = "".join(samples[t][2] for t, state in case.inputs["scl"] if state == "Z")
    check(len(bus) == 57 and "".join(bus[i] for i in (8, 18, 27, 37, 46, 55)) == "100001",
          "wrong NACK or ACK sequence")
    word = int(bus[38:46]+bus[47:55], 2)
    return trace, word, margin


def accepts(case, trace):
    try:
        judge(case, trace)
    except Violation:
        return False
    return True


def grade(lines, payload, trials, probes):
    check(len(lines) == len(payload)//6, "truncated capture")
    for index, expected in probes:
        check(lines[index] == f"0 1 {expected:08b}", "bad sensor status or bus not idle")
    rows = []
    last = 1  # Output ownership is unconstrained until the first reset edge.
    for flags, bit, start, case, base in trials:
        check(all(v == "0 1 -" for v in lines[last:start]), "drove during reload")
        samples = lines[start:start+case.clocks]
        trace, word, margin = observe(case, samples)
        check(word == 401 | flags << 13, "decoded word mismatch")
        accepted = [f for f in FLAGS if accepts(reference(bit, f), trace)]
        check(accepted == [flags], "missed wrong alarm control")
        original = accepts(base, trace)
        check(original == (flags == 0), "unexpected original alarm verdict")
        rows.append(dict(flags=flags, bit=bit, word=word, margin=margin,
                         original=original, rejected=len(FLAGS)-len(accepted)))
        last = start+case.clocks+3
    check(last == len(lines), "unexpected extra clocks")
    return rows


def sources():
    return dict(rtl=sha256(oe.design().encode()).hexdigest(), model=model_inputs(),
                checker=digest(Path(__file__)), bench=digest(BENCH), ram=digest(release.RAM),
                cells=oe.read(ROOT/"evidence/gate-matrix.json")["cell_models"])


def validate(data, net_hash):
    check(data["sources"] == sources() and data["netlist"] == net_hash
          and data["level"] == "RTL and zero-delay final gates, behavioral SRAM"
          and data["hz"] == 48_000_000 and data["clocks"] == 445331 and data["probes"] == 168,
          "unrelated alarm evidence")
    check(data["images"] == [sha256(image(f"sensor/401/{f}")).hexdigest() for f in FLAGS]
          and len(set(data["images"])) == 8 and image("sensor/401") == image("sensor/401/7"),
          "wrong alarm images")
    check(data["rtl_samples"] == data["gate_samples"] ==
          "bc90eac57f87b9d01847303626dd4ca1cd9e6fa00aa00c41a7a4557fb2a9a8bc"
          and data["controller"] == "08e12ed34642b1806097153cb04f29ebcfb747c77fca6423de1e8326e9e79ed6",
          "capture mismatch")
    check([(r["flags"], r["bit"]) for r in data["rows"]] == [(f, i) for f in FLAGS for i in BITS]
          and all(r["word"] == 401 | r["flags"] << 13 and r["original"] is (r["flags"] == 0)
                  and r["rejected"] == 7 and r["margin"] == 28 for r in data["rows"]),
          "wrong alarm result")


def inputs(net):
    check(digest(net) == oe.read(ROOT/"evidence/joint-final.json")["route"]["hashes"]["nl"],
          "expected the checkpoint 10 netlist")
    check(sources()["cells"] == {p.name: digest(p) for p in release.CELLS}, "changed cell models")
    return sources()


def run(net):
    before = inputs(net)
    payload, trials, probes = vectors()
    rtl = simulate(WORK/"rtl", payload)
    gates = simulate(WORK/"gate", payload, net)
    check(inputs(net) == before, "changed inputs during simulation")
    return compare(net, payload, trials, probes, rtl, gates)


def compare(net, payload, trials, probes, rtl, gates):
    inputs(net)
    check(rtl[1:] == gates[1:], "RTL and gates disagree after first reset edge")
    rows = grade(gates, payload, trials, probes)
    def samples(lines):
        return sha256(("\n".join(lines[1:])+"\n").encode()).hexdigest()
    result = dict(sources=sources(), netlist=digest(net), hz=48_000_000,
                  level="RTL and zero-delay final gates, behavioral SRAM",
                  clocks=len(gates), probes=len(probes), controller=sha256(payload).hexdigest(),
                  images=[sha256(image(f"sensor/401/{f}")).hexdigest() for f in FLAGS],
                  rtl_samples=samples(rtl), gate_samples=samples(gates), rows=rows)
    validate(result, oe.read(ROOT/"evidence/joint-final.json")["route"]["hashes"]["nl"])
    return result


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("net", type=Path)
    args = cli.parse_args()
    result = run(args.net.resolve())
    oe.save(WORK/"alarms.json", result)
    print(len(result["rows"]), "alarm cases passed")
