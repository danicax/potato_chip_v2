"""Run a program file on the chip's model, and with --chip on the Verilog too: python3 chip/run.py FILE [--chip]

    pins rx tx                  names for the chip's pins, from uio[0] up
    idle tx 1                   level that the chip drives before the first instruction. A pin without this line is let go
    input rx 1 100:0 200:1      levels that the other side puts on a pin: 1 at first, 0 from clock 100 on, 1 from clock 200 on. Pins are pulled up otherwise
    send 40 0 65                at clock 40 the host sends the word 65 to group 0
    share 50 3 7                at clock 50 the host puts 7 into shared register 3
    run 500                     number of clocks
    expect pin tx Z 104:0       what the chip must do with a pin: let go at first, 0 from clock 104 on. An error if it does anything else
    expect byte 65              the next record for the host must be this one
    group 4                     the lines that follow are a program for the next group, run by 1, 2 or 4 lanes
    data 16 1 2 3               in a group: data words 16, 17 and 18
"""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arch.lanes import Lanes
from arch.machine import Fault
from chip.asm import image
from chip.cosim import PINS, compare, rename


def levels(words):
    """["1", "100:0"] -> [(0, "1"), (100, "0")]"""
    return [(0, words[0])] + [(int(t), v) for t, v in (w.split(":") for w in words[1:])]


def parse(text):
    job = dict(pins=[], idle={}, inputs={}, says={}, clocks=500, want_pins={}, want=[], program=[])
    group = None
    for number, line in enumerate(text.splitlines(), 1):
        words = line.split(";")[0].split()
        head = words[0] if words else ""
        if group is None and not words:
            continue
        if head == "group":
            group = [[], int(words[1]) if len(words) > 1 else 1, {}]
            job["program"].append(group)
        elif group is not None:
            if head == "data":
                group[2].update({int(words[1]) + i: int(w, 0) for i, w in enumerate(words[2:])})
            else:
                group[0].append(line)
        elif head == "pins":
            job["pins"] = words[1:]
        elif head == "idle":
            job["idle"][words[1]] = words[2]
        elif head == "input":
            job["inputs"][words[1]] = levels(words[2:])
        elif head in ("send", "share"):     # the message takes three bytes, and the last one arrives on the named clock
            job["says"][int(words[1]) - 2] = (head == "send", int(words[2]), int(words[3], 0))
        elif head == "run":
            job["clocks"] = int(words[1])
        elif words[:2] == ["expect", "pin"]:
            job["want_pins"][words[2]] = levels(words[3:])
        elif head == "expect":
            job["want"].append((words[1], int(words[2], 0) if len(words) > 2 else 0))
        else:
            raise Fault(f"line {number}: cannot read {line!r}")
    job["program"] = [("\n".join(t), k, d) for t, k, d in job["program"]]
    return job


def play(job):
    """The model and every pad level it saw. A pad shows what the chip drives, else the input, else 1."""
    pins = job["pins"]
    image(pins, job["program"], job["idle"])    # refuses everything that the chip could not load
    m = Lanes(pins, job["idle"], most=4, together=True)
    out = m.load(job["program"])
    pads, did = [], {p: [(0, out[p])] for p in pins}
    for t in range(job["clocks"]):
        level = {p: next((v for at, v in reversed(job["inputs"].get(p, [(0, "1")])) if at <= t), "1") for p in pins}
        level.update({p: v for p, v in out.items() if v != "Z"})
        pads.append([int(level[p]) for p in pins] + [1] * (len(PINS) - len(pins)))
        m.drive(level)
        say = job["says"].get(t - 2)
        if say and not say[0]:
            m.write(*say[1:])
        new = m.step(1)
        if say and say[0]:
            m.give(*say[1:])
        for p in pins:
            if new[p] != out[p]:
                did[p].append((t, new[p]))
        out = dict(new)
    return m, pads, did


def problems(job, m, did):
    out = [f"{p}: expected {want}, got {did[p]}" for p, want in job["want_pins"].items() if did[p] != want]
    got = [(r[2], r[3]) for r in m.records]
    if job["want"] and got != job["want"]:
        out.append(f"records: expected {job['want']}, got {got}")
    out += [f"clock {t}: lane {n} stopped: {why}" for t, n, why in m.faults]
    out += [f"group {c.group} lane {c.index}: a timed instruction came too late" for c in m.contexts if c.late]
    return out + ([f"clock {m.full}: a record was lost, because the group's queue was full"] if m.full is not None else [])


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("file", type=Path)
    a.add_argument("--chip", action="store_true", help="also run the Verilog and compare every clock")
    a.add_argument("--image", type=Path, metavar="FILE", help="write the bytes that `load` of chip/board.py sends to a real chip")
    a = a.parse_args()
    job = parse(a.file.read_text())
    m, pads, did = play(job)
    for p in job["pins"]:
        print(f"pin {p:8}", did[p][0][1], *(f"{t}:{v}" for t, v in did[p][1:]))
    for clock, n, kind, value, _ in m.records:
        print(f"clock {clock}: group {m.contexts[n].group} lane {m.contexts[n].index} sent {kind} {value}")
    bad = problems(job, m, did)
    if a.chip:
        compare(rename(job["program"], job["pins"]), pads, idle=rename_idle(job), says=job["says"])
        print("the Verilog does the same on every clock")
    print(*bad, sep="\n") if bad else None
    if a.image:
        a.image.write_bytes(bytes(image(job["pins"], job["program"], job["idle"])))
    sys.exit(bool(bad))


def rename_idle(job):
    return {PINS[job["pins"].index(p)]: v for p, v in job["idle"].items()}


if __name__ == "__main__":
    main()
