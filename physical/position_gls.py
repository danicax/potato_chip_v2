"""Replay the simultaneous position + USB demo using the timed checkpoint executables."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from hashlib import sha256

from experiments import registered_oe as oe
from physical import timed_gls as gls
from v2 import position
from v2.physical import ROOT, digest

RECORD = ROOT/"evidence/position-gls.json"


def validate(report):
    oe.require(report["source"] == digest(Path(__file__)) and report["demo"] == digest(position.RECORD)
               and report["timed"] == digest(gls.RECORD), "stale concurrent replay")
    rows = report["runs"]
    oe.require([r["corner"] for r in rows] == ["slow","typ","fast"] and all(
        r["clocks"]==2201 and r["frames"]==13 and r["records"]==8 and
        r["packets"]==1 and r["events"]>40 and r["host_checks"]>1700 for r in rows),
        "missing concurrent gate trial")
    oe.require(len({r["sample_sha256"] for r in rows})==1 and
               len({r["event_sha256"] for r in rows})==3, "wrong gate comparison")


def run():
    joint = oe.read(gls.JOINT)
    timed = oe.read(gls.WORK/"report.json")
    gls.validate(timed)
    oe.require(timed == oe.read(gls.RECORD),"use the verified timed build")
    position.validate(oe.read(position.RECORD))
    w,raw,records,packets = position.trial(0,short=True)
    rows = []
    for corner,column in gls.TRIALS:
        work = gls.WORK/corner/"position"
        work.mkdir(parents=True,exist_ok=True)
        gls.prepare(work, w.stream)
        with (work/"run.log").open("w") as log:
            subprocess.run(["vvp","../run"],cwd=work,stdout=log,stderr=subprocess.STDOUT,
                           check=True,timeout=360)
        lines = (work/"out").read_text().splitlines()
        result = gls.grade(w.stream,raw,lines,(work/"events").read_text().splitlines(),
                           gls.arrivals(joint,corner,column))
        # Here the normal command is a host FIFO pop rather than status.
        for i in range(w.boot,w.t):
            oe.require(lines[i].split()[2]==f"{raw[3*i+2]:08b}",f"host data mismatch {i}")
        rows.append(dict(corner=corner,frames=len(w.transactions),records=len(records),
                         packets=packets,host_checks=w.t-w.boot,**result))
        print(corner,rows[-1],flush=True)
    report = dict(source=digest(Path(__file__)),demo=digest(position.RECORD),timed=digest(gls.RECORD),
                  stimulus_sha256=sha256(w.stream).hexdigest(),runs=rows)
    validate(report)
    oe.save(gls.WORK/"position.json",report)
    return report


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true")
    args = cli.parse_args()
    report = run()
    if args.check:
        oe.require(report == oe.read(RECORD),"timed position replay changed")
