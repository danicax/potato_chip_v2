"""Map the same 3-group SystemVerilog source used in the 48 MHz sensor sweep."""
from pathlib import Path
import json
import subprocess
from .sensor import WORK, filtered
from v2 import physical as p


def run():
    folder = WORK / "map"
    folder.mkdir(parents=True, exist_ok=True)
    src = folder / "project.sv"
    src.write_text(filtered(p.fixed_rtl("extended", 3)))
    (folder / "cells.lib").write_bytes(p.LIB.read_bytes())
    (folder / "map.ys").write_text(p.SCRIPT)
    (folder / "abc.constr").write_text("set_driving_cell sg13cmos5l_buf_1\nset_load 10\n")
    with (folder / "map.log").open("w") as log:
        subprocess.run(["yosys", "-s", "map.ys"], cwd=folder, stdout=log, stderr=subprocess.STDOUT, check=True)
    return dict(p.area(json.loads((folder / "stats.json").read_text())["design"], 3),
                library_sha256=p.digest(p.LIB), rtl_sha256=p.digest(src),
                mapper_sha256=p.digest(Path(__file__)), netlist_sha256=p.digest(folder / "mapped.v"))


if __name__ == "__main__":
    answer = run()
    (WORK / "filter-map.json").write_text(json.dumps(answer, indent=2) + "\n")
    print(answer)
