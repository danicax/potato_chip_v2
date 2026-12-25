"""Which parts of the Verilog do our tests never exercise?

    python3 chip/quality/coverage.py [--reuse]

Replays everything that the tests send to the pins on the unchanged chip, and lists each line or branch that never ran and each signal bit that never went both up and down.
Being exercised is not the same as being checked: chip/quality/planted.py looks at that."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from chip.cosim import MEMORY, RTL, TOOLS
from chip.quality.planted import recorded


def points(path):
    """{(file, line, kind, what): count}, added up over the three groups."""
    out = {}
    for line in path.read_text(errors="replace").splitlines():
        found = re.match(r"C '(.*)' (\d+)$", line)
        if found:
            f = dict(part.split("\x02", 1) for part in found[1].split("\x01")[1:])
            key = (Path(f["f"]).name, int(f["l"]), f["page"].split("/")[0], f.get("o", ""))
            out[key] = out.get(key, 0) + int(found[2])
    return out


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--reuse", action="store_true", help="use the inputs recorded last time")
    a = a.parse_args()
    folder = ROOT / "build/planted"
    folder.mkdir(parents=True, exist_ok=True)
    inputs = recorded(folder, a.reuse)
    (folder / "clock.vlt").write_text('`verilator_config\npublic_flat_rw -module "tt_um_lanes" -var "clock"\n')
    subprocess.run([TOOLS / "verilator", "--cc", "--exe", "--build", "-O3", "--coverage-line", "--coverage-toggle", "-Wno-fatal", "-Wno-lint", "-Wno-style", "--no-timing", "--top-module", "tt_um_lanes", folder / "clock.vlt",
                    "--Mdir", folder / "cover", *RTL, MEMORY, ROOT / "chip/quality/harness.cpp", "-CFLAGS", "-O2 -DCOVER", "-o", "cover"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([folder / "cover/cover", inputs, "0", "0", folder / "cover.dat"], check=True)
    for kind, name in (("v_line", "lines"), ("v_branch", "branches"), ("v_toggle", "signal bits, up and down")):
        ours = {k: n for k, n in points(folder / "cover.dat").items() if k[2] == kind and k[0] in {Path(r).name for r in RTL}}
        never = sorted(k for k, n in ours.items() if not n)
        print(f"{len(ours) - len(never)} of {len(ours)} {name}")
        for file, line, _, what in never:
            print(f"    never: {file}:{line} {what}")


if __name__ == "__main__":
    main()
