"""Bound data/OE ordering at each digital port with OpenSTA.

Negative margins flag a path pair for investigation. They do not establish a
reachable glitch. Masking impossible simultaneous transitions requires a separate
reachability argument. External pad and multiplexer delays are outside this check.
"""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import subprocess

CORNERS = {"slow_1p08V_125C": "slow_1p08V_3p0V_125C",
           "typ_1p20V_25C": "typ_1p2V_3p3V_25C",
           "fast_1p32V_m40C": "fast_1p32V_3p6V_m40C"}
EDGES = {"on": ("oe", "rise_to", "min"), "off": ("oe", "fall_to", "max"),
         "early": ("out", "to", "min"), "late": ("out", "to", "max")}
PERIOD, UNCERTAINTY = 20.833, 0.25


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def queries():
    result = {}
    for i in range(7):
        for kind, (port, edge, delay) in EDGES.items():
            name = f"uio_{port}[{i}]"
            command = f"report_checks -{edge} [get_ports {{{name}}}] -path_delay {delay} -digits 7"
            result[kind + str(i)] = (name, command)
    return result


def margins(arrivals):
    on, off = arrivals["on"], arrivals["off"]
    first, last = arrivals["early"], arrivals["late"]
    if first > last or not all(math.isfinite(t) for t in (on, off, first, last)):
        raise ValueError("invalid arrivals")
    return {"turn_on_ns": round(on - last, 7),
            "release_same_edge_ns": round(first - off, 7),
            "release_if_held_one_cycle_ns": round(PERIOD - UNCERTAINTY + first - off, 7)}


def parse(text):
    if re.search(r"^(Error|Warning):", text, re.M):
        raise ValueError("check OpenSTA warnings before trusting output windows")
    queries_by_name = queries()
    result = [dict(pin=i, arrivals_ns={}, launch={}) for i in range(7)]
    for part in text.split("@@PIN ")[1:]:
        key, body = part.split("\n", 1)
        end, = re.findall(r"^Endpoint: (\S+)", body, re.M)
        start, = re.findall(r"^Startpoint: (\S+)", body, re.M)
        if key not in queries_by_name or end != queries_by_name.pop(key)[0]:
            raise ValueError("wrong endpoint, duplicate or unexpected path " + key)
        arrival = re.search(r"^\s*(-?[0-9.]+)\s+data arrival time", body, re.M)
        if not arrival:
            raise ValueError("missing arrival " + key)
        pin, kind = int(key[-1]), key[:-1]
        result[pin]["arrivals_ns"][kind] = float(arrival[1])
        result[pin]["launch"][kind] = start
    if queries_by_name:
        raise ValueError("missing paths " + ", ".join(queries_by_name))
    for row in result:
        row.update(margins(row["arrivals_ns"]))
    return result


def launch_sets(net):
    """Resolve register names in this netlist, never fixed numeric instance IDs."""
    regs = {}
    for inst, value in re.findall(r"sg13cmos5l_df\w+\s+(\w+)\s*\([^;]*?\.Q\(([^)]+)\)", net.read_text()):
        regs[value.strip().lstrip(chr(92)).replace(" ", "")] = inst
    result = {}
    for domain in ("firmware", "fast_msb", "fast_lsb"):
        launches = {}
        for key in queries():
            i, oe = int(key[-1]), key.startswith(("on", "off"))
            if domain == "firmware":
                net_name = f"enable[{i}]" if oe else f"level[{i}]"
            else:
                bit = 7 if domain == "fast_msb" else 0
                net_name = "engine.enabled" if oe else f"engine.shifter[{bit}]"
            if net_name not in regs:
                raise ValueError(f"cannot identify {net_name} in {net}")
            launches[key] = regs[net_name]
        result[domain] = launches
    return result


def measure(root, pdk, work, variant=None, launches=False):
    libs = pdk / "libs.ref"
    if variant:
        net = root / variant / "mapped.v"
        if digest(net) != json.loads((root / "maps.json").read_text())[variant]:
            raise ValueError("wrong map for the timing manifest")
        mapped = (root / "mapped.tcl").read_text().split("check_setup -verbose")[0]
        report = dict(level="mapped gates, ideal clock", variant=variant,
                      constraints_sha256=digest(root / "mapped.tcl"))
    else:
        final = root / "runs/wokwi/final"
        net = final / "nl/tt_um_lanes.nl.v"
        spef = final / "spef/nom/tt_um_lanes.nom.spef"
        sdc = root / "src/signoff.sdc"
        metadata = json.loads((root / "variant.json").read_text())
        if metadata["rtl_sha256"] != digest(root / "src/project.sv"):
            raise ValueError("stale source")
        if digest(sdc) != "f07314b70b85ac8d32dd843c362c3fa8a2ec661d83567f8757da5ff14e92a78b":
            raise ValueError("different signoff SDC")
        report = dict(level="routed gates, nominal SPEF", variant=metadata,
                      spef_sha256=digest(spef), constraints_sha256=digest(sdc))
    report.update(netlist_sha256=digest(net), checker_sha256=digest(Path(__file__)), corners={})
    domains = {"all": {}}
    if launches:
        domains.update(launch_sets(net))
    work.mkdir(parents=True, exist_ok=False)
    for corner, io in CORNERS.items():
        cell = libs / f"sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{corner}.lib"
        io_lib = libs / f"sg13cmos5l_io/lib/sg13cmos5l_io_{io}.lib"
        sram = libs / ("sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_"
                       + corner.replace("m40C", "m55C") + ".lib")
        env = dict(os.environ, CELL_LIB=str(cell), SRAM_LIB=str(sram), NETLIST=str(net))
        if variant:
            commands = [mapped]
        else:
            env.update(SDC=str(sdc), SPEF=str(spef), IO_LIB=str(io_lib))
            commands = ["set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um",
                        f"define_corners nom_{corner}",
                        *[f"read_liberty -corner nom_{corner} $::env({key})"
                          for key in ("CELL_LIB", "IO_LIB", "SRAM_LIB")],
                        "read_verilog $::env(NETLIST)", "link_design tt_um_lanes",
                        "read_sdc $::env(SDC)", "read_spef $::env(SPEF)"]
        for domain, drivers in domains.items():
            commands.append(f"puts {{@@DOMAIN {domain}}}")
            for key, (_, query) in queries().items():
                if drivers:
                    query += f" -from [get_pins {{{drivers[key]}/CLK}}]"
                commands.extend([f"puts {{@@PIN {key}}}", query])
        script, log = work / (corner + ".tcl"), work / (corner + ".log")
        script.write_text("\n".join([*commands, "exit"]) + "\n")
        with log.open("w") as dest:
            subprocess.run(["sta", "-no_splash", "-exit", script], cwd=work, env=env,
                           stdout=dest, stderr=subprocess.STDOUT, check=True, timeout=240)
        logs = log.read_text().split("@@DOMAIN ")
        if re.search(r"^(Error|Warning):", logs[0], re.M) or len(logs) != len(domains) + 1:
            raise ValueError("incomplete launch analysis, review " + str(log))
        results = {}
        for part in logs[1:]:
            domain, text = part.split("\n", 1)
            rows = parse(text)
            if domain not in domains or domain in results:
                raise ValueError("invalid domain " + domain)
            for key, src in domains[domain].items():
                if rows[int(key[-1])]["launch"][key[:-1]] != src:
                    raise ValueError("wrong launch for " + key)
            results[domain] = rows
            print(corner, domain, {k: min(p[k] for p in rows)
                                   for k in margins(rows[0]["arrivals_ns"])}, flush=True)
        report["corners"][corner] = dict(log_sha256=digest(log), cells_sha256=digest(cell),
                                          sram_sha256=digest(sram), pins=results.pop("all"),
                                          by_launch=results)
    (work / "windows.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("package", type=Path, help="timing package with --mapped or completed route directory")
    cli.add_argument("output", type=Path, help="fresh output directory")
    cli.add_argument("--launches", action="store_true", help="also compare co-launched firmware and fast replies")
    cli.add_argument("--mapped", help="timing bundle identifier, e.g. extended-g3")
    cli.add_argument("--pdk", type=Path, default=os.environ.get("V2_PDK", str(Path.home() /
        "pdk/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l")))
    args = cli.parse_args()
    measure(args.package.resolve(), args.pdk.resolve(), args.output.resolve(), args.mapped, args.launches)
