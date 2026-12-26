"""Move selected existing repeaters through the channel between SRAM 1 and 2."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from physical.loads import require
from v2.physical import digest, once

SOURCE = Path(__file__).resolve().parent
PARENT = "0400e1e50f2cec5e93c9c9ec7bfcdb946aa9eb5f9972aae131f52bc8a0d86f3f"
# Lower-left placement targets in database units. Detailed placement
# legalizes these requests, with every unselected component frozen.
DOWN = {18506: (1104000, 268380), 18505: (1085760, 230580), 18504: (1088640, 185220),
        18503: (1088640, 136080), 18502: (1104960, 94500)}
UP = {18131: (1100640, 98280), 18130: (1091040, 124740), 18129: (1083360, 166320),
      18128: (1090080, 211680), 18127: (1101120, 253260)}
TRIALS = {"down": DOWN, "up": UP, "both": {**DOWN, **UP}}


def recipe(name):
    targets = TRIALS[name]
    locations = " ".join(f"wire{k} {x} {y}" for k, (x, y) in targets.items())
    text = (SOURCE/"hold.tcl").read_text()
    prefix = text[:text.index("set db ")]
    suffix = text[text.index("detailed_placement "):]
    tcl = prefix + "set moves {" + locations + "}\n" + """set frozen {}
set touched {}
set selected {}
foreach {name x y} $moves {
    set inst [$b findInst $name]
    if {[[$inst getMaster] getName] ne "sg13cmos5l_buf_1" ||
        [$inst getPlacementStatus] ne "PLACED"} {error "unexpected buffer $name"}
    lappend selected $name
    foreach pin {A X} {
        set net [[$inst findITerm $pin] getNet]
        if {[$net getSigType] ne "SIGNAL"} {error "non-signal edit"}
        if {[$net getName] ni $touched} {
            if {[$net getWire] eq "NULL"} {error "unrouted input"}
            lappend touched [$net getName]
            odb::dbWire_destroy [$net getWire]
        }
    }
}
foreach i [$b getInsts] {
    if {[$i getPlacementStatus] eq "PLACED" && [$i getName] ni $selected} {
        lappend frozen $i
        $i setPlacementStatus FIRM
    }
}
foreach {name x y} $moves {
    [$b findInst $name] setLocation $x $y
}
puts "SRAM moves $moves"
puts "Affected nets $touched"
""" + suffix
    shell = (SOURCE/"hold.sh").read_text()
    shell = once(shell, "7b1185705ec192f529a0b26e41fa5b56e91c173f8e5aa30b1a93408d4d1e35cf", PARENT)
    shell = once(shell, "50|60)", name+")")
    return shell, tcl


def run(base, parent, name, dest):
    require(digest(parent/"rerouted.odb") == PARENT, "expected checkpoint 10")
    shell, tcl = recipe(name)
    with TemporaryDirectory() as tmp:
        part = Path(tmp)/"physical/oe_margin"
        part.mkdir(parents=True)
        for other in ("oe_eco", "pin_windows.py"):
            (part.parent/other).symlink_to(SOURCE.parent/other)
        (part/"hold.sh").write_text(shell)
        (part/"hold.tcl").write_text(tcl)
        subprocess.run(["bash", part/"hold.sh", base, parent, name, dest], check=True)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for key in ("base", "parent", "dest"):
        cli.add_argument(key, type=Path)
    cli.add_argument("--trial", choices=TRIALS, required=True)
    args = cli.parse_args()
    run(args.base.resolve(), args.parent.resolve(), args.trial, args.dest.resolve())
