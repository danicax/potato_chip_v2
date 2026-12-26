"""Protect short paths exposed after shortening the SRAM route."""
from argparse import ArgumentParser
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from physical import margins
from physical.loads import require
from physical.oe_margin import shorten
from v2.physical import ROOT, digest, once

SOURCE = shorten.SOURCE
REPORT = ROOT/"evidence/sram-trials.json"
CUTOFF_PS = 3


def winner():
    report = margins.read(REPORT)
    require(report["repair_seed"] is not None, "no placement suitable for a delay trial")
    selected, = [r for r in report["trials"] if r["name"] == report["repair_seed"]]
    return selected


def paths(raw, stress):
    """Joint 300 ps / ±7.5% results with 3,333 endpoints in each corner."""
    rows = []
    for corner, edge in (("fast_1p32V_m40C", "hold"), ("slow_1p08V_125C", "setup")):
        key = corner+"_750"
        log = raw/(key+".log")
        require(digest(log) == stress["runs"][key]["log"], "unrelated guard log")
        text = log.read_text()
        summary, _ = margins.parse(text, 750)
        require(summary == stress["runs"][key]["rows"], "guard log summary changed")
        block = text.split("@@POINT 1 750 300\n")[1].split("@@POINT ")[0]
        body = block.split("@@EDGE "+edge+"\n")[1].split("@@EDGE ")[0]
        rows.append(margins.endpoints(body, margins.sta.EDGES[edge])[0])
    require(rows[0].keys() == rows[1].keys(), "wrong endpoint set")
    return rows


def ranking(raw, stress):
    hold, setup = paths(raw, stress)
    result = []
    for pin, (slack, src) in sorted(hold.items(), key=lambda p: p[1][0]):
        if slack >= CUTOFF_PS/1000:
            break
        match = re.fullmatch(r"_(\d+)_/D", pin)
        require(match and setup[pin][0] > 1, "unsafe unreviewed setup path")
        result.append(dict(target=int(match[1]), hold_ns=slack, start=src,
                           setup_ns=setup[pin][0], setup_start=setup[pin][1]))
    require(0 < len(result) <= 20, "review guard cutoff")
    return result


def recipe(database, ranked):
    ids = " ".join(str(r["target"]) for r in ranked)
    text = (SOURCE/"hold.tcl").read_text()
    tcl = text[:text.index("# Worst fast-corner")] + "set targets {"+ids+"}\n" + text[text.index("set touched"):]
    shell = (SOURCE/"hold.sh").read_text()
    shell = once(shell, "7b1185705ec192f529a0b26e41fa5b56e91c173f8e5aa30b1a93408d4d1e35cf", database)
    return once(shell, "50|60)", f"{CUTOFF_PS})"), tcl


def run(base, parent, dest):
    selected = winner()
    require(digest(parent/"rerouted.odb") == selected["database"], "wrong placement for guard trial")
    ranked = ranking(parent/"stress", selected["stress"])
    shell, tcl = recipe(selected["database"], ranked)
    with TemporaryDirectory() as tmp:
        part = Path(tmp)/"physical/oe_margin"
        part.mkdir(parents=True)
        for name in ("oe_eco", "pin_windows.py"):
            (part.parent/name).symlink_to(SOURCE.parent/name)
        (part/"hold.sh").write_text(shell)
        (part/"hold.tcl").write_text(tcl)
        subprocess.run(["bash", part/"hold.sh", base, parent, str(CUTOFF_PS), dest], check=True)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for key in ("base", "parent", "dest"):
        cli.add_argument(key, type=Path)
    args = cli.parse_args()
    run(args.base.resolve(), args.parent.resolve(), args.dest.resolve())
