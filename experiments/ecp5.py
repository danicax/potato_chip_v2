"""Offline fit of the frozen digital core. No board pinout, PLL or bitstream."""
from argparse import ArgumentParser
import os
from pathlib import Path
import shutil
import subprocess

from experiments import registered_oe as oe
from physical import checkpoint_release, timed_gls
from v2 import position
from v2.physical import ROOT

WORK = ROOT / "build/fpga"
SOURCE = "../checkpoint10/src/project.sv"


def run(args, log, timeout=600):
    with (WORK/log).open("w") as out:
        subprocess.run(args, cwd=WORK, check=True, stdout=out, stderr=subprocess.STDOUT,
                       env={**os.environ, "HOME":str(WORK/"home")}, timeout=timeout)


def replay(stream, ref, name):
    timed_gls.prepare(WORK,stream)
    run(["vvp","gatecheck"],f"{name}.log")
    samples = (WORK/"out").read_text().splitlines()
    oe.require(len(samples)*3 == len(ref) == len(stream), "truncated FPGA memory replay")
    # The first edge resets OE. Host read data is known after edge two.
    for i,line in enumerate(samples):
        data,enable,host = line.split()
        value,mask,status = ref[3*i:3*i+3]
        if i:
            oe.require((data,enable)==(f"{value & mask:08b}",f"{mask:08b}"),
                       f"{name} output mismatch at {i}")
        if i>=2:
            oe.require(host==f"{status:08b}",f"{name} host mismatch at {i}")
    (WORK/"out").replace(WORK/f"{name}.out")
    print(f"{name} matched over {len(samples)} clocks",flush=True)


def check_memory():
    checkpoint_release.unpack(ROOT/"build/checkpoint10")
    (WORK/"home").mkdir(parents=True,exist_ok=True)
    shutil.copyfile(Path(__file__).with_name("ecp5_ram.sv"),WORK/"memory.sv")
    run(["iverilog","-g2012","-DSIM","-s","gatecheck","-o","gatecheck",
         "memory.sv",SOURCE,"../../tests/gatecheck.sv"],"compile.log")
    replay(*timed_gls.vectors(),"lookup")
    w,ref,_,_ = position.trial(0)
    replay(w.stream,ref,"combined")


def summarize(report, speed):
    clock, = report["fmax"].values()
    path, = [p["path"] for p in report["critical_paths"]
             if p["from"]==p["to"] and p["from"].startswith("posedge")]
    return dict(device="ECP5-85F", package="CABGA381", seed=1, speed=speed,
                board_io="unconstrained", clock_mhz=clock,
                start=path[0]["from"]["cell"], end=path[-1]["to"]["cell"],
                resources={k:v for k,v in report["utilization"].items() if v["used"]})


def fit(speed):
    check_memory()
    run(["yosys","-q","-l","synth.log","-p",
         f"read_verilog -sv -DSIM memory.sv {SOURCE}; synth_ecp5 -top tt_um_lanes -json core.json"],
        "warnings.log")
    name = f"grade{speed}"
    # A missed 48 MHz constraint is a failing command. Retain the report.
    report = WORK/(name+".json")
    if report.exists():
        report.unlink()
    try:
        run(["nextpnr-ecp5","--85k","--package","CABGA381","--speed",str(speed),"--json","core.json",
             "--freq","48","--seed","1","--lpf-allow-unconstrained","--report",report.name],name+".log")
    finally:
        if report.is_file():
            result = summarize(oe.read(report),speed)
            oe.save(WORK/(name+"-summary.json"),result)
            print(result["clock_mhz"],flush=True)
    clock = result["clock_mhz"]
    oe.require(clock["constraint"]==48 and clock["achieved"]>=48,"FPGA clock missed")
    print(f"Internal clock estimate {clock['achieved']:.2f} MHz, board I/O unconstrained")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--speed",type=int,choices=(6,7,8),default=8)
    cli.add_argument("--memory-only",action="store_true")
    args = cli.parse_args()
    if args.memory_only:
        check_memory()
    else:
        fit(args.speed)
