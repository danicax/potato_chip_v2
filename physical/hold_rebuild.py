"""Repeat the selected delay edit on the new, separately reproduced G3 route."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess

from experiments import registered_oe as oe
from physical import hold_final as final, oe_rebuild as parent, oe_review, rebuild
from physical.loads import require
from v2.physical import ROOT, digest

COMMIT = "5d0c26923fc2f3b35b85a4b34269c6d052dbe905"
REFERENCE = ROOT/"evidence/hold-final.json"
PREVIOUS = ROOT/"evidence/oe-rebuild.json"
EXACT_DIGEST = "97da81f2da3b78384bfd2b977105a89051448baeb546f7e8329d87b7ee3c5212"
DATED_DIGEST = "9ecf27dcc07ad6222ba61f839a5d11d2b71e0aa7678ac1faf7a6ddf9bd9b6207"


def measurements(record):
    result = parent.normalized(record)
    # The stress collector verifies this file against the tested netlist.
    # Compare its contents separately, ignoring only the SPEF date.
    require(result["stress"]["inputs"].pop("SPEF") == record["windows"]["spef_sha256"],
            "stress inputs differ from nominal timing")
    return result


def validate(record):
    ref, base = oe.read(REFERENCE), oe.read(PREVIOUS)
    parent.validate(base)
    final.validate(ref)
    require(record["commit"] == COMMIT and record["parent"] == digest(PREVIOUS)
            and record["reference"] == digest(REFERENCE) and record["checker"] == digest(Path(__file__))
            and record["comparison"] == base["comparison"] and record["silicon_signoff"] is False,
            "wrong hold repeat provenance")
    require(record["source_database"] == base["databases"]["powered"] and
            record["edited_database"] == ref["database"] and record["source_database"] != ref["database"]
            and record["selected"] == ref["selected"] == "hold50", "unrelated delay edit")
    require(record["exact"]["nl"] == ref["route"]["hashes"]["nl"]
            and record["exact"]["pnl"] == ref["power_netlist"]
            and parent.fingerprint(record["exact"]) == EXACT_DIGEST
            and parent.fingerprint({k: r["common"] for k, r in record["dated"].items()}) == DATED_DIGEST,
            "different timing, mask, placement or logic")
    for key, row in record["dated"].items():
        require(row["reference"] == parent.hashes(ref)[key] and row["rebuild"] != row["reference"]
                and oe_review.hashes([row["rebuild"]]), "missing fresh " + key)
    require(record["repeat_precheck"] != ref["precheck_sha256"] and record["repeat_report"] != digest(REFERENCE)
            and oe_review.hashes([record["repeat_report"], record["repeat_precheck"], record["edit_log"]])
            and record["edit_log"] != final.selection()[1]["route_log"]
            and record["semantic_digest"] == parent.fingerprint(measurements(ref))
            and record["prechecks"] == ref["route"]["prechecks"] and record["corners"] == ref["route"]["corners"]
            and record["gates"] == ref["gates"] and record["firmware"] == ref["firmware"]
            and record["traces"] == [r["trace_sha256"] for r in ref["waveforms"]["rows"]]
            and record["sweeps"] == {k: v["log"] for k, v in ref["stress"]["runs"].items()},
            "missing verification or different measurements")


def collect(original, fresh, repeat, checkout, replay=False):
    def git(*args):
        return subprocess.check_output(["git", "-C", checkout, *args], text=True).strip()
    require(git("rev-parse", "HEAD") == COMMIT and not git("status", "--porcelain"),
            "expected a clean checkout of the published delay trial")
    ref, base = oe.read(REFERENCE), oe.read(PREVIOUS)
    parent.validate(base)
    final.validate(ref)
    published = oe.read(checkout/"evidence/hold-final.json")
    require(dict(published, checker=ref["checker"]) == ref
            and published["checker"] == digest(checkout/"physical/hold_final.py"),
            "measured baseline differs from the published experiment")
    for file, sha in {**final.hc.sources(), **ref["sources"], **oe_review.oe_chain.scripts()}.items():
        require(digest(checkout/file) == sha, "different experiment source " + file)
    require(digest(fresh/"checks/oe-route.json") == base["repeat_report"] and
            digest(fresh/"powered/rerouted.odb") == base["databases"]["powered"],
            "expected the independent checkpoint 08 route")
    before, after = original/"finish", repeat/"hold50/finish"
    require(rebuild.exact(original/"rerouted.odb", repeat/"hold50/rerouted.odb") == ref["database"],
            "different edited database")
    for path in ("rerouted.def", "tt_um_lanes.nl.v", "tt_um_lanes.pnl.v", "hold.sh", "hold.tcl", "threshold-ps"):
        rebuild.exact(original/path, repeat/"hold50"/path)
    if replay:
        final.replay(after/"runs/wokwi/final", fresh/"antenna"/oe_review.NET, repeat/"checks")
    new = final.collect(fresh/"powered", fresh/"antenna", repeat/"hold50", repeat/"checks",
                        repeat/"stress", repeat=True)
    a, b = parent.raw(before, ref), parent.raw(after, new)
    exact = {k: rebuild.exact(a/p, b/p) for k, p in parent.EXACT.items()}
    dated = {k: rebuild.dates(a/p, b/p, k) for k, p in rebuild.DATED.items()}
    require({k: r["rebuild"] for k, r in dated.items()} == parent.hashes(new), "mixed timing files")
    left, right = measurements(ref), measurements(new)
    for key in sorted(set(left) | set(right)):
        require(key in left and key in right and left[key] == right[key], "repeat mismatch in " + key)
    path = repeat/"checks/hold-final.json"
    oe.save(path, new)
    result = dict(commit=COMMIT, checker=digest(Path(__file__)), parent=digest(PREVIOUS), reference=digest(REFERENCE),
                  comparison=base["comparison"], silicon_signoff=False, selected=new["selected"],
                  source_database=digest(fresh/"powered/rerouted.odb"), edited_database=new["database"],
                  edit_log=digest(repeat/"hold50/edit.log"), exact=exact, dated=dated,
                  repeat_precheck=new["precheck_sha256"], repeat_report=digest(path),
                  semantic_digest=parent.fingerprint(right), prechecks=new["route"]["prechecks"],
                  corners=new["route"]["corners"], gates=new["gates"], firmware=new["firmware"],
                  traces=[r["trace_sha256"] for r in new["waveforms"]["rows"]],
                  sweeps={k: v["log"] for k, v in new["stress"]["runs"].items()})
    validate(result)
    return result


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for field in ("original", "fresh", "repeat", "checkout", "output"):
        cli.add_argument(field, type=Path)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    data = collect(args.original.resolve(), args.fresh.resolve(), args.repeat.resolve(),
                   args.checkout.resolve(), args.replay)
    oe.save(args.output, data)
    print(data["selected"], data["comparison"], data["corners"])
