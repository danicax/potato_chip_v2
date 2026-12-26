"""Choose delay targets from the measured checkpoint 09 joint stress test."""
from argparse import ArgumentParser
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from physical import margins
from physical.loads import require
from physical.oe_margin import balanced
from v2.physical import ROOT, digest, once

SOURCE = Path(__file__).resolve().parent
PARENT = "f851d227b8c6b8e4c8f110b32c5ca245c2c1d8559058f87fd045846efea48838"
CUTOFFS = {0: 6, 5: 13, 10: 30}
TRIALS = {"j0": 0, "j5": 5, "j10": 10, "aligned": 10}
FAST = "fast_1p32V_m40C_600"
SLOW = "slow_1p08V_125C_600"


def measured(raw, key, edge):
    ref = margins.read(ROOT/"evidence/hold-final.json")
    log = raw/(key+".log")
    require(ref["database"] == PARENT and digest(log) == ref["stress"]["runs"][key]["log"],
            "expected the checkpoint 09 stress log")
    text = log.read_text()
    rows, _ = margins.parse(text, 600)
    require(rows == ref["stress"]["runs"][key]["rows"], "inconsistent joint stress report")
    part = text.split("@@POINT 1 600 300\n")[1].split("@@POINT ")[0]
    block = part.split("@@EDGE "+edge+"\n")[1].split("@@EDGE ")[0]
    return margins.endpoints(block, margins.sta.EDGES[edge])[0]


def ranked(raw):
    hold = measured(raw, FAST, "hold")
    setup = measured(raw, SLOW, "setup")
    require(set(hold) == set(setup), "different endpoint sets")
    rows = []
    for pin, (slack, start) in sorted(hold.items(), key=lambda pair: pair[1][0]):
        if slack >= max(CUTOFFS)/1000:
            break
        m = re.fullmatch(r"_(\d+)_/D", pin)
        require(m and setup[pin][0] > 0, "unreviewed D input")
        rows.append(dict(target=int(m[1]), hold_ns=slack, start=start,
                         setup_ns=setup[pin][0], setup_start=setup[pin][1]))
    for cutoff in CUTOFFS:
        targets(rows, cutoff)
    return rows


def targets(rows, cutoff):
    chosen = [r for r in rows if r["hold_ns"] < cutoff/1000]
    ids = [r["target"] for r in chosen]
    require(len(ids) == len(set(ids)) == CUTOFFS[cutoff] and
            [r["target"] for r in chosen if r["setup_ns"] < 1] == [64560],
            "review delay targets and short buffer choice")
    return ids


def recipe(rows, cutoff, aligned=False):
    """Freeze the previous four cells and add a smaller buffer on the tight SRAM path."""
    ids = targets(rows, cutoff)
    text = balanced.recipe()
    start, end = text.index("# Worst fast-corner"), text.index("set touched")
    tcl = text[:start] + "set targets {"+" ".join(map(str, ids))+"}\n" + text[end:]
    if aligned:
        require(cutoff == 10, "placement trial uses the 10 ps target list")
        # Free rows below the long horizontal SRAM nets. Align each new
        # output with the old register D pin to avoid a parallel M3 run.
        tcl = once(tcl, "    $inst setLocation $x $y", """    if {$n == 65298} {set x 1185600; set y 56700}
    if {$n == 64559} {set x 1222560; set y 60480}
    $inst setLocation $x $y""")
    shell = (SOURCE/"hold.sh").read_text()
    shell = once(shell, "7b1185705ec192f529a0b26e41fa5b56e91c173f8e5aa30b1a93408d4d1e35cf", PARENT)
    shell = once(shell, "50|60)", f"{cutoff})")
    return shell, tcl


def run(base, parent, raw, cutoff, dest, aligned=False):
    shell, tcl = recipe(ranked(raw), cutoff, aligned)
    require(digest(parent/"rerouted.odb") == PARENT, "expected the four-delay database")
    with TemporaryDirectory() as tmp:
        part = Path(tmp)/"physical/oe_margin"
        part.mkdir(parents=True)
        for name in ("oe_eco", "pin_windows.py"):
            (part.parent/name).symlink_to(SOURCE.parent/name)
        (part/"hold.sh").write_text(shell)
        (part/"hold.tcl").write_text(tcl)
        subprocess.run(["bash", part/"hold.sh", base, parent, str(cutoff), dest], check=True)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for field in ("base", "parent", "raw", "dest"):
        cli.add_argument(field, type=Path)
    cli.add_argument("--cutoff", type=int, choices=CUTOFFS, required=True)
    cli.add_argument("--aligned", action="store_true")
    args = cli.parse_args()
    run(args.base, args.parent, args.raw, args.cutoff, args.dest, args.aligned)
