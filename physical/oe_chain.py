"""Verify how the registered placement became the input to the final timing edits."""
from pathlib import Path
import re

from experiments.registered_oe import require
from physical.eco import connectivity
from physical import rebuild, route_markers
from v2.physical import digest, ROOT

PLACEMENT = "f9b2b8975e1b954e59e9929d27a8c43a508068ddb6ec86857b7f6f99767d8d94"
PLACED_NETLIST = "75c22b42f58b27ccdd899d2d3f62846746f1bab23be8725d3ffaeb3c13638f30"
NETLIST = "tt_um_lanes.nl.v"
RECIPE = ROOT/"physical/oe_eco"
# From the pre-power-fix trial after fill, which auto-connected the diodes.
# The explicit pre-fill repair must preserve these final shapes and delays.
POST_FILL = {
    "gds": "dd0a81f64160406f6b359590ca237e5f3fcbc1d5c4b18cf3110589af7005d2fc",
    "spef": "cc155fb97e40adce85fbecbea142c568bd28f7c93793cc1c20b52c508a3f74ec",
    "nom_fast_1p32V_m40C": "316d56615ce731053969da04ce3584ea4ac9aac09ae58a67b45b4cb1f300db74",
    "nom_slow_1p08V_125C": "99be944bd20ffa8365fac8ca54ff4ca94db3d27b260aaf47eb1f94e55fb77972",
    "nom_typ_1p20V_25C": "16118294a6f8fe10c051a630c885b885bdcbdc83da358312346ecc640656ce35",
}


def diode_delta(old, new):
    """The only permitted new loads are single-terminal PDK antenna diodes."""
    before, extra = connectivity.signature(old)
    require(not extra, "unexpected placement edits")
    inserted = {}
    for name in sorted(set(new["cells"]) - set(old["cells"])):
        cell = new["cells"].pop(name)
        ports = cell["connections"]
        require(cell["type"] == "sg13cmos5l_antennanp" and not cell.get("parameters")
                and set(ports) == {"A"} and len(ports["A"]) == 1 and type(ports["A"][0]) is int,
                "unexpected cell at antenna repair")
        inserted[name] = ports["A"][0]
    after, extra = connectivity.signature(new)
    require(not extra and inserted and before == after, "non-diode wiring change")
    attached = {b for cell in new["cells"].values() for bits in cell["connections"].values() for b in bits}
    require(all(bit in attached for bit in inserted.values()), "floating antenna cell")
    return dict(nets=len(before), terminals=sum(len(terms) for _, terms in before),
                diodes=sorted(inserted), protected_nets=len(set(inserted.values())))


def scripts():
    files = [Path(__file__).resolve(), Path(route_markers.__file__).resolve(),
             Path(rebuild.__file__).resolve(), ROOT/"physical/oe_guard.tcl",
             *sorted(RECIPE.glob("*.sh")), *sorted(RECIPE.glob("*.tcl"))]
    return {str(f.relative_to(ROOT)): digest(f) for f in files}


def final_count(folder):
    matches = re.findall(r"Number of violations = (\d+)\.", (folder/"edit.log").read_text())
    require(matches and matches[-1] == "0", "missing final clean route for " + folder.name)


PNL = "tt_um_lanes.pnl.v"
SUPPLIES = {"VDD": "VPWR", "VSS": "VGND"}


def diode_ports(text, *, before=False):
    """Audit the exact OpenROAD named-port form, including escaped bus nets."""
    cells = re.findall(r"\bsg13cmos5l_antennanp\s+(\S+)\s*\(([^;]*)\);", text)
    expected = {f"ANTENNA_{i}" for i in range(1, 45)}
    require(text.count("sg13cmos5l_antennanp") == len(cells) == len(expected) and
            {name for name, _ in cells} == expected, "missing, duplicate or unknown antenna diode")
    loads = {}
    for name, body in cells:
        ports = {}
        for item in body.split(","):
            port = re.fullmatch(r"\s*\.(\w+)\(\s*([^\s(),]+)\s*\)\s*", item)
            require(port and port[1] not in ports, "bad diode port on " + name)
            ports[port[1]] = port[2]
        signal = ports.pop("A", None)
        require(signal and signal not in SUPPLIES.values(), "bad signal on " + name)
        loads[name] = signal
        unpowered = before and int(name.split("_")[1]) >= 20
        require(ports == ({} if unpowered else SUPPLIES), "wrong diode supplies on " + name)
    return loads


def power_audit(repair, powered):
    finish = powered/"finish"
    final = finish/"runs/wokwi/final"
    old, new, filled = repair/PNL, powered/PNL, final/"pnl"/PNL
    signals = diode_ports(old.read_text(), before=True)
    require(signals == diode_ports(new.read_text()) == diode_ports(filled.read_text()),
            "diode signal changed during power repair or fill")
    for name in (NETLIST, "edit.log", "rerouted.drc"):
        require(digest(repair/name) == digest(powered/name), "different signal route report")
    for name in ("rerouted.odb", "rerouted.def", NETLIST, PNL, "edit.log"):
        require(digest(powered/name) == digest(finish/"input"/name), "stale signoff input " + name)
    log = (powered/"power.log").read_text()
    require("Verified 44 diode loads and 88 supply terminals. Connected 50." in log and
            all(f"All shapes on net {rail} are connected." in log for rail in SUPPLIES.values())
            and all(f"Found 0 {kind} violations." in log for kind in ("net", "pin")), "failed power repair")
    return dict(diodes=len(signals), connected=len(signals)*len(SUPPLIES),
                missing_before=sum(int(n.split("_")[1]) >= 20 for n in signals)*len(SUPPLIES),
                pnl_sha256=[digest(p) for p in (old, new, filled)],
                without_dates={name: rebuild.canonical((final/path).read_bytes(), name)
                               for name, path in rebuild.DATED.items()})


def collect(base, guides, detour, short, antenna, repair, powered):
    placement = base/"runs/wokwi/45-openroad-resizertimingpostgrt"
    require(digest(placement/"tt_um_lanes.odb") == PLACEMENT, "different post-global-route placement")
    require(all(digest(d/NETLIST) == PLACED_NETLIST for d in (placement, guides, short)),
            "changed original netlist")
    report = route_markers.summarize((guides/"alternate.drc").read_text())
    for d, drc in ((detour, "pass0.drc"), (short, "short.drc"), (antenna, "pass*.drc"), (repair, "rerouted.drc")):
        paths = list(d.glob(drc))
        require(paths and all(p.stat().st_size == 0 for p in paths), "missing or nonempty DRC output")
        final_count(d)
    for d in (antenna, repair):
        text = (d/"edit.log").read_text()
        for kind in ("net", "pin"):
            counts = re.findall(r"Found (\d+) " + kind + r" violations\.", text)
            require(counts and counts[-1] == "0", "outstanding antenna violations")
    delta = diode_delta(connectivity.load(placement/NETLIST), connectivity.load(antenna/NETLIST))
    dbs = [placement/"tt_um_lanes.odb", guides/"alternate.odb", detour/"pass0.odb",
           short/"short.odb", antenna/"clean.odb", repair/"rerouted.odb", powered/"rerouted.odb"]
    stages = ("placed", "alternate", "detour", "short", "antenna", "repair", "powered")
    return dict(scripts=scripts(), markers=report, delta=delta, power=power_audit(repair, powered),
                original_sha256=PLACED_NETLIST, cleaned_sha256=digest(antenna/NETLIST),
                databases={k:digest(p) for k,p in zip(stages,dbs)})


def validate(record, comparison):
    require(record["scripts"] == scripts() and record["original_sha256"] == PLACED_NETLIST and
            record["cleaned_sha256"] == comparison["original_sha256"], "unrelated physical chain")
    delta = record["delta"]
    require((delta["nets"], delta["terminals"]) == (39695, 117013) and
            delta["nets"] == comparison["nets"] and len(delta["diodes"]) == len(set(delta["diodes"])) and
            0 < delta["protected_nets"] <= len(delta["diodes"]) and
            comparison["terminals"] == delta["terminals"] + len(delta["diodes"]), "incomplete connectivity")
    report = record["markers"]
    require(report["total"] == 40 and report["by_layer"] == {"Short Metal4": 40}
            and report["distinct_signals"] == 4 and report["busiest_signals"] ==
            {"net18810": 37, "net18244": 1, "clknet_7_17_0_clk_regs": 1, "clknet_7_18_0_clk_regs": 1},
            "missing failing routing control")
    require(delta["diodes"] == [f"ANTENNA_{i}" for i in range(20, 45)] and
            delta["protected_nets"] == 24, "wrong antenna protection")
    require(record["databases"] == {
        "placed": PLACEMENT,
        "alternate": "b52fe5a5c3824fd87b1a7f5d2803ac9adf8a6a0d858e9531bb096b77f296927f",
        "detour": "e7a6c57965c819753377e5298097c7a4e2e81060579b702964fa1bf0054bdd3f",
        "short": "d110e9e65d4532378ace3ae5a98a8fa2fcd05fff9c1a4d8f7a82e8e9ad20b693",
        "antenna": "17678a5c699e6c6d30d45e57166bc4d79d7a343ae91749110b3c3fd408e0fc5b",
        "repair": "2d1ceb0d6b095d5a998676adc96b3c237690f37820d60b60e4a7808e2e937110",
        "powered": "7b1185705ec192f529a0b26e41fa5b56e91c173f8e5aa30b1a93408d4d1e35cf",
    }, "unrecognized placement or repair database")
    power = record["power"]
    require(power["diodes"] == 44 and power["missing_before"] == 2*len(delta["diodes"])
            and power["connected"] == 2*power["diodes"] and power["without_dates"] == POST_FILL
            and power["pnl_sha256"] == [
                "80f26a66622a8dc2cf748535a43927ce338acbb77b4556a74febd362d077b6b2",
                "4e5ceb6c5be97f4573eb733595b61c13c7197382ae8e2c74e0309b85aa0e69b4",
                "7a6ed518f04c33fa726e41e4844a370c123b61fa081cd7263820abd302ea9415"],
            "diode supply or final layout changed")


def negative_control(antenna, work):
    """Read the clean-wiring, failing-electrical control without signoff claims."""
    from experiments.registered_oe import read
    from physical import pin_windows as pw
    trial = antenna/"trial"
    windows = read(trial/"windows/windows.json")
    require(windows["netlist_sha256"] == digest(antenna/NETLIST) and
            windows["spef_sha256"] == digest(antenna/"tt_um_lanes.nom.spef"), "stale control inputs")
    results = {}
    for c in pw.CORNERS:
        log = (trial/(c+".log")).read_text()
        require(not re.search(r"^(Warning|Error):", log, re.M), "unclean control STA")
        pins = windows["corners"][c]["pins"]
        minimum = min(pw.margins(p["arrivals_ns"])["turn_on_ns"] for p in pins)
        setup, = re.findall(r"^worst slack max\s+(-?[\d.]+)$", log, re.M)
        hold, = re.findall(r"^worst slack min\s+(-?[\d.]+)$", log, re.M)
        results[c] = dict(setup_ns=float(setup), hold_ns=float(hold), turn_on_ns=minimum,
                          electrical=log.split("Startpoint:", 1)[0].count("(VIOLATED)"))
    return dict(proof=read(work/"pre-repair/reset.json"), cold=read(work/"pre-repair/cold.json"),
                before=results)
