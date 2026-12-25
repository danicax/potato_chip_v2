"""Pin-only Verilator runner. One (ui, uio, enable/reset) triple per clock."""
import hashlib
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
RTL = sorted((ROOT/"v2/rtl").glob("*.sv"))
RAM = ROOT/"pulse/rtl/sram_256x32_sim.v"


def build(variant=3, groups=3):
    sources = [*RTL,RAM,ROOT/"tests/pins.cpp"]
    key = hashlib.sha256(b"".join(f.read_bytes() for f in sources)).hexdigest()[:16]
    work = ROOT/f"build/pinbench/{key}-{variant}-{groups}"
    work.mkdir(parents=True,exist_ok=True)
    exe = work/"Vtt_um_lanes"
    if not exe.exists():
        with (work/"build.log").open("w") as log:
            cmd = ["verilator","--cc","--exe","--build","-j","3","--Mdir",str(work),
                   "--top-module","tt_um_lanes","-Wno-fatal",f"-GVARIANT={variant}",f"-GGROUPS={groups}",
                   *map(str,sources)]
            if subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT).returncode:
                raise RuntimeError((work/"build.log").read_text()[-2500:])
    return exe


def simulate(stream, variant=3, groups=3):
    if len(stream)%3:
        raise ValueError("incomplete host cycle")
    output = subprocess.run([str(build(variant,groups))], input=stream,stdout=subprocess.PIPE,check=True).stdout
    if len(output)!=len(stream):
        raise ValueError("incomplete pin capture")
    return output
