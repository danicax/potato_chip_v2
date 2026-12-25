"""Join the executed route, gate replay and SPEF timing with fail-closed hashes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from physical import pin_windows as pw, verify_route as vr
from v2 import gate_matrix as matrix
from v2.physical import ROOT, fixed_rtl, digest
from v2.report import need


def read(path):
    return json.loads(path.read_text())


def window_margins(data):
    need(set(data["corners"]) == set(pw.CORNERS), "need slow, typical and fast pin checks")
    rows = []
    for corner, results in data["corners"].items():
        need(set(results["by_launch"]) == {"firmware", "fast_msb", "fast_lsb"}, "incomplete launch domains")
        for domain, pins in dict(all=results["pins"], **results["by_launch"]).items():
            need([x["pin"] for x in pins] == list(range(7)), "incomplete pin coverage")
            for pin in pins:
                bounds = pw.margins(pin["arrivals_ns"])
                need(all(pin[k] == v for k, v in bounds.items()), "inconsistent pin margin")
                need(set(pin["launch"]) == set(pw.EDGES) and all(pin["launch"].values()), "missing launch")
            rows.append(dict(corner=corner, domain=domain,
                             worst_turn_on_ns=min(x["turn_on_ns"] for x in pins),
                             negative_turn_on=sum(x["turn_on_ns"] < 0 for x in pins),
                             worst_held_release_ns=min(x["release_if_held_one_cycle_ns"] for x in pins)))
    return rows


def validate(route, windows, report):
    variant = route["variant"]
    need(variant == windows["variant"] == dict(name="extended", groups=3,
        rtl_sha256=sha256(fixed_rtl("extended", 3).encode()).hexdigest()), "wrong routed source")
    need(route["hashes"]["nl"] == windows["netlist_sha256"] == report["gates"]["netlist_sha256"], "mixed netlists")
    need(windows["level"] == "routed gates, nominal SPEF" and len(windows["spef_sha256"]) == 64
         and windows["constraints_sha256"] == digest(ROOT/"physical/src/signoff.sdc")
         and windows["checker_sha256"] == digest(ROOT/"physical/pin_windows.py"), "wrong extracted timing input")
    need(report["pin_margins"] == window_margins(windows), "stale window summary")
    need(report["gates"]["frames"] == 568 and report["gates"]["clocks"] == 133693, "replay missing")
    need(report["sources"] == sources(), "changed review harness")
    need(not report["silicon_signoff"] and not report["independent_rebuild"], "missing independent validation")


def sources():
    files = [Path(__file__), Path(vr.__file__)]
    return dict(matrix.sources(), **{str(f.resolve().relative_to(ROOT)):digest(f) for f in files})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", type=Path, help="Tiny Tapeout route audit JSON")
    parser.add_argument("netlist", type=Path, help="final functional netlist")
    parser.add_argument("windows", type=Path, help="extracted pin windows with --launches")
    parser.add_argument("output", type=Path)
    a = parser.parse_args()
    route = read(a.route)
    windows = read(a.windows)
    need(digest(a.netlist) == route["hashes"]["nl"] == windows["netlist_sha256"], "wrong netlist")
    result = dict(sources=sources(), gates=matrix.replay(a.netlist, "zero-delay final gate replay, behavioral SRAM"), pin_margins=window_margins(windows),
                  silicon_signoff=False, independent_rebuild=False)
    validate(route, windows, result)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(result, indent=2) + "\n")
    print(result["gates"])


if __name__ == "__main__":
    main()
