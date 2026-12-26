"""Compare the placement repair on the original and independently rebuilt parent routes."""
from argparse import ArgumentParser
from pathlib import Path

from experiments import registered_oe as oe
from physical import hold_rebuild, joint_final, oe_rebuild, oe_review, rebuild
from physical.loads import require
from v2.physical import ROOT, digest

REFERENCE = ROOT/"evidence/joint-final.json"
PARENT = ROOT/"evidence/hold-rebuild.json"
# The five exact files and five date-normalized files from the first layout.
CONTENTS = "8b5971db70266b1d5d6ebdc01483f655f904f464aba65ebf2d67a9ae3cdfd492"


def measurements(data):
    result = hold_rebuild.measurements(data)
    # The two OpenROAD logs have run-specific times and memory. Verify their
    # final counts and placement inputs separately in joint_final.collect.
    del result["edit_log"]
    require(result["fine"]["inputs"].pop("SPEF") == data["windows"]["spef_sha256"], "wrong fine sweep")
    return result


def validate(record):
    ref = oe.read(REFERENCE)
    parent = oe.read(PARENT)
    hold_rebuild.validate(parent)
    joint_final.validate(ref)
    require(record["checker"] == digest(Path(__file__)) and record["parent"] == digest(PARENT)
            and record["reference"] == digest(REFERENCE) and record["comparison"] == parent["comparison"]
            and record["silicon_signoff"] is False and record["parent_database"] == parent["edited_database"]
            and record["database"] == ref["database"] != parent["edited_database"], "wrong repeat source")
    require(record["edit_log"] != ref["edit_log"] and record["precheck"] != ref["precheck_sha256"]
            and record["repeat_report"] != record["reference"]
            and oe_review.hashes([record["edit_log"], record["precheck"], record["repeat_report"]]),
            "missing fresh result")
    require(set(record["exact"]) == set(oe_rebuild.EXACT)
            and record["exact"]["nl"] == ref["route"]["hashes"]["nl"]
            and record["exact"]["pnl"] == ref["power_netlist"] and record["exact"]["lef"] == ref["route"]["hashes"]["lef"]
            and oe_review.hashes(record["exact"].values()) and set(record["dated"]) == set(rebuild.DATED)
            and record["contents"] == CONTENTS == oe_rebuild.fingerprint([record["exact"],
                {k: v["common"] for k, v in record["dated"].items()}]), "different final design")
    for key, item in record["dated"].items():
        require(item["reference"] == oe_rebuild.hashes(ref)[key] != item["rebuild"]
                and oe_review.hashes([item["rebuild"], item["common"]]), "stale date or timing input")
    require(record["results"] == oe_rebuild.fingerprint(measurements(ref))
            and record["corners"] == ref["route"]["corners"] and record["prechecks"] == ref["route"]["prechecks"]
            and record["traces"] == [row["trace_sha256"] for row in ref["waveforms"]["rows"]]
            and record["firmware"] == ref["firmware"] and record["gates"] == ref["gates"]
            and record["sweeps"] == {k: v["log"] for group in ("stress", "fine")
                                    for k, v in ref[group]["runs"].items()}, "different timing or logic")


def collect(original, repeat, fresh, parent, replay):
    ref, history = oe.read(REFERENCE), oe.read(PARENT)
    joint_final.validate(ref)
    hold_rebuild.validate(history)
    require(digest(parent/"checks/hold-final.json") == history["repeat_report"] and
            digest(fresh/"checks/oe-route.json") == oe.read(hold_rebuild.PREVIOUS)["repeat_report"],
            "missing independently rebuilt parent")
    for file in ("rerouted.odb", "rerouted.def", "hold.sh", "hold.tcl", "threshold-ps", "tt_um_lanes.nl.v",
                 "tt_um_lanes.pnl.v"):
        rebuild.exact(original/"edit"/file, repeat/"edit"/file)
    new = joint_final.collect(fresh/"powered", fresh/"antenna", parent/"hold50", repeat, replay)
    first = oe_rebuild.raw(original/"edit/finish", ref)
    second = oe_rebuild.raw(repeat/"edit/finish", new)
    exact = {k: rebuild.exact(first/f, second/f) for k, f in oe_rebuild.EXACT.items()}
    dated = {k: rebuild.dates(first/f, second/f, k) for k, f in rebuild.DATED.items()}
    require({k: d["rebuild"] for k, d in dated.items()} == oe_rebuild.hashes(new), "unrelated mask or delays")
    a, b = measurements(ref), measurements(new)
    for key in sorted(set(a) | set(b)):
        require(key in a and key in b and a[key] == b[key], "different measurements " + key)
    report = repeat/"checks/joint-final.json"
    oe.save(report, new)
    result = dict(checker=digest(Path(__file__)), comparison=history["comparison"], parent=digest(PARENT),
                  reference=digest(REFERENCE), repeat_report=digest(report), silicon_signoff=False,
                  database=new["database"], parent_database=new["parent_database"], edit_log=new["edit_log"],
                  precheck=new["precheck_sha256"], exact=exact, dated=dated,
                  contents=oe_rebuild.fingerprint([exact, {k: v["common"] for k, v in dated.items()}]),
                  results=oe_rebuild.fingerprint(b), corners=new["route"]["corners"],
                  prechecks=new["route"]["prechecks"], gates=new["gates"], firmware=new["firmware"],
                  traces=[row["trace_sha256"] for row in new["waveforms"]["rows"]],
                  sweeps={k: v["log"] for group in ("stress", "fine") for k, v in new[group]["runs"].items()})
    validate(result)
    return result


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("original", "repeat", "fresh", "parent", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    result = collect(args.original.resolve(), args.repeat.resolve(), args.fresh.resolve(),
                     args.parent.resolve(), args.replay)
    oe.save(args.output, result)
    print(result["comparison"], result["corners"])
