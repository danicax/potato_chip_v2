"""Replay every width pair and the firmware and independent cases on fixed netlists."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path

from . import challenge as ch
from .physical import ROOT, digest

MAPS = {"extended":"physical/extended-g3/mapped.v", "events":"event-candidate/map/mapped.v",
        "filter":"sensor/map/mapped.v"}


def inputs():
    wires = [ch.tidal(), *ch.firmware_frames(), *ch.extended_profiles()]
    if len(wires) != 135 or sum(w.t for w in wires) != 133693 or sum(len(w.transactions) for w in wires) != 568:
        raise ValueError("missing gate vectors")
    return wires


def replay(netlist, level):
    wires = inputs()
    if ch.pin_judge.selftest() != 12:
        raise ValueError("judge calibration failed")
    row = ch.gates(wires,netlist)
    row.update(level=level, stimulus_sha256=sha256(b"".join(w.stream for w in wires)).hexdigest())
    return row


def sources():
    files = [Path(__file__), Path(ch.__file__), ROOT/"tests/gatecheck.sv", ROOT/"v2/pin_judge.py",
             ROOT/"v2/bench.py", ch.SPEC, ch.RAM]
    return {str(f.resolve().relative_to(ROOT)):digest(f) for f in files}


def run():
    results = {}
    for label, rel in MAPS.items():
        results[label] = replay(ROOT/"build"/rel, "zero-delay mapped gates, behavioral SRAM")
        print(label, results[label], flush=True)
    return dict(results=results, sources=sources(), experimental_options_enabled=False,
                cell_models={f:digest(ROOT/".tools"/f) for f in ("sg13cmos5l_udp.v","sg13cmos5l_stdcell.v")})


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT/"build/gate-matrix.json")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(run(), indent=2) + "\n")
