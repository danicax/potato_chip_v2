"""Run the 60 ps trial with a short buffer on the already delayed SRAM path."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

SOURCE = Path(__file__).resolve().parent


def recipe():
    text = (SOURCE/"hold.tcl").read_text()
    old = "    set inst [odb::dbInst_create $b $master $name]"
    if text.count(old) != 1:
        raise ValueError("the placement recipe changed")
    return text.replace(old, """    set cell $master
    if {$n == 64560} {set cell [$db findMaster sg13cmos5l_buf_4]}
    set inst [odb::dbInst_create $b $cell $name]""")


def run(base, powered, dest):
    with TemporaryDirectory() as tmp:
        part = Path(tmp)/"physical/oe_margin"
        part.mkdir(parents=True)
        for name in ("oe_eco", "pin_windows.py"):
            (part.parent/name).symlink_to(SOURCE.parent/name)
        (part/"hold.sh").write_bytes((SOURCE/"hold.sh").read_bytes())
        (part/"hold.tcl").write_text(recipe())
        subprocess.run(["bash", part/"hold.sh", base, powered, "60", dest], check=True)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for field in ("base", "powered", "dest"):
        cli.add_argument(field, type=Path)
    args = cli.parse_args()
    run(args.base, args.powered, args.dest)
