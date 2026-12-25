"""OpenSTA timing for raw mapped netlists, using the actual three SRAM libraries."""
from hashlib import sha256
import json
from pathlib import Path
import os
import re
import subprocess
import sys


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def parse(text):
    if re.search(r"^Error:|not found|unconstrained endpoints|not linked|black box", text, re.M | re.I):
        raise ValueError("Review incomplete timing model in STA log")
    def value(kind, edge):
        values = re.findall(rf"^{kind} {edge}\s+(-?[0-9]+\.[0-9]+)\s*$", text, re.M)
        if len(values) != 1:
            raise ValueError(f"missing or duplicate {kind} {edge}")
        return float(values[0])
    return dict(setup_ns=value("worst slack", "max"), hold_ns=value("worst slack", "min"),
                setup_tns_ns=value("tns", "max"), hold_tns_ns=value("tns", "min"),
                electrical_violations=len(re.findall(r"\(VIOLATED\)", text.split("Startpoint:")[0])))


def run(root, pdk, names):
    data = json.loads((root / "maps.json").read_text())
    corners = ("slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m40C")
    results = {}
    if names and not set(names).issubset(data):
        raise ValueError("unknown variant")
    for name in names or data:
        netlist = root / name / "mapped.v"
        if digest(netlist) != data[name]:
            raise ValueError("wrong gate netlist for " + name)
        results[name] = dict(netlist_sha256=data[name], corners={})
        for corner in corners:
            logic = pdk / f"libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{corner}.lib"
            memory = pdk / ("libs.ref/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_"
                            + corner.replace("m40C", "m55C") + ".lib")
            env = dict(os.environ, CELL_LIB=str(logic), SRAM_LIB=str(memory), NETLIST=str(netlist))
            log = netlist.parent / (corner + ".log")
            with log.open("w") as f:
                subprocess.run(["sta", "-no_splash", "-exit", "mapped.tcl"], cwd=root,
                               stdout=f, stderr=subprocess.STDOUT, env=env, check=True, timeout=300)
            row = parse(log.read_text())
            row.update(cells_sha256=digest(logic), sram_sha256=digest(memory), log_sha256=digest(log))
            results[name]["corners"][corner] = row
            print(name, corner, row["setup_ns"], row["hold_ns"], row["electrical_violations"], flush=True)
    report = dict(level="mapped gates, ideal clock, no routing", constraints_sha256=digest(root / "mapped.tcl"),
                  sta=subprocess.check_output(["sta", "-version"], text=True).strip(), rows=results)
    (root / "timing.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    run(Path.cwd(), Path(os.environ["V2_PDK"]), sys.argv[1:])
