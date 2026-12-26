"""Compare a clean registered G3 build with the original checkpoint 08 artifacts.

The original and fresh gate reports must pass physical.oe_review first.
This is same-tool repeatability. External delays and silicon are outside it.
"""
from argparse import ArgumentParser
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from physical import oe_chain, oe_review, rebuild
from physical.loads import require
from v2.physical import ROOT, digest

COMMIT = "2d512434c3393086db0832ee87cf21dbbe359cb6"
STEPS = (13, 16, 17, 18, 19, 21, 22, 28, 29, 33, 35, 36, 38, 40, 42, 45)
STAGE_DIGEST = "34ddba86ada09ad67bef8cce68eba3fcd8aa413619f547d0ef78f92e28ccfbd9"
EXACT = dict(rebuild.FLAT, pnl="pnl/tt_um_lanes.pnl.v")
EXACT_DIGEST = "c45c48dbb5ca2f1d677b0f46f3b89ee52294467e12e4376f4dcd7fae3b1ed060"
REFERENCE = ROOT/"evidence/oe-route.json"
GUIDES = {
    "alternate.guide": "c4fa65c365a5f3ca81e4b578ed815a2f0766e28287faf099b5793840ec24b1e4",
    "guided.odb": "0afe6fc7aaf17bde64badb4aed95f6511970033ca01f1f170dcf5b0fa1190a09",
    "alternate.drc": "cb6e1c98ea25709581588f879d0af9efb1c85c05a75e09e32b49e026b144f07b",
}
# Initial pass followed by 28 optimization rounds. The detour step
# subsequently fixes the 40 remaining shorts.
VIOLATIONS = [36616, 21589, 20564, 2662, 697, 386, 194, 187, 173, 165,
              99, 84, 78, 78, 52, 52, 51, 100, 50, 50, 50, 47, 47, 47,
              47, 81, 42, 40, 40]


def routing_history(guides):
    results = {name: digest(guides/name) for name in GUIDES}
    log = (guides/"edit.log").read_text()
    steps = re.findall(r"\[INFO DRT-0195\] Start (\d+)(?:st|nd|rd|th) (.+) iteration\.", log)
    expected = [(str(i), "optimization" if i <= 10 or i in (17, 25)
                 else "stubborn tiles" if i in (14, 16, 21) else "guides tiles")
                for i in range(len(VIOLATIONS))]
    counts = [int(n) for n in re.findall(r"Number of violations = (\d+)\.", log)]
    require(results == GUIDES and steps == expected and counts == VIOLATIONS,
            "different routing history")
    return dict(files=results, violations=counts)


def fingerprint(values):
    return sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def stages(original, fresh):
    require(not original.samefile(fresh), "placement is not a separate build")
    out = {}
    for step in STEPS:
        ref, = (original/"runs/wokwi").glob(f"{step}-*/tt_um_lanes.odb")
        out[str(step)] = rebuild.exact(ref, fresh/ref.relative_to(original))
    require(fingerprint(out) == STAGE_DIGEST, "placement stages differ from checkpoint 08")
    return out


def normalized(report):
    """Keep all measured values, stimulus and output digests, even the negative controls."""
    record = deepcopy(report)
    # Precheck XML has per-test runtimes. Dated files are compared with
    # rebuild.dates, including every field except the date itself.
    del record["precheck_sha256"], record["route"]["hashes"]["gds"], record["sdf"]
    for part in ("windows", "loads"):
        del record[part]["spef_sha256"]
    for row in record["waveforms"]["rows"]:
        del row["sdf_sha256"]
    return record


def raw(finish, record):
    route = rebuild.vr.verify(finish)
    del route["pending"]
    require(route == record["route"] and digest(finish/"check/precheck.xml") == record["precheck_sha256"],
            "wrong physical report or precheck log")
    final = finish/"runs/wokwi/final"
    return final


def hashes(record):
    return dict(gds=record["route"]["hashes"]["gds"], spef=record["windows"]["spef_sha256"],
                **{"nom_"+k: v for k, v in record["sdf"].items()})


def validate(data):
    ref = json.loads(REFERENCE.read_text())
    require(data["commit"] == COMMIT and data["checker"] == digest(Path(__file__))
            and data["reference"] == digest(REFERENCE) and data["manifest"] == oe_review.MANIFEST
            and data["comparison"] == "clean checkout, same VM and PDK"
            and data["silicon_signoff"] is False, "rebuild provenance")
    require(data["routing"] == dict(files=GUIDES, violations=VIOLATIONS), "routing history")
    require(set(data["stages"]) == {str(i) for i in STEPS} and fingerprint(data["stages"]) == STAGE_DIGEST
            and data["stages"]["45"] == oe_chain.PLACEMENT and data["databases"] == ref["chain"]["databases"],
            "missing or mismatched route stage")
    require(data["semantic_digest"] == fingerprint(normalized(ref)) and
            data["synthesis"] == "ec10c724ff22942b304bde0ea6ace1e59d19b4f1a188d4c1e4de7a69dd0a62d8"
            and set(data["exact"]) == set(EXACT) and data["exact"]["nl"] == ref["route"]["hashes"]["nl"]
            and data["exact"]["pnl"] == ref["chain"]["power"]["pnl_sha256"][-1]
            and data["exact"]["lef"] == ref["route"]["hashes"]["lef"]
            and fingerprint(data["exact"]) == EXACT_DIGEST
            and oe_review.hashes([*data["exact"].values(), data["repeat_report"], data["repeat_precheck"]]),
            "different gate or layout result")
    require(set(data["dated"]) == set(rebuild.DATED), "missing dated files")
    for key, pair in data["dated"].items():
        require(pair["reference"] == hashes(ref)[key] and pair["common"] == oe_chain.POST_FILL[key]
                and oe_review.hashes([pair["rebuild"]]) and pair["reference"] != pair["rebuild"],
                "stale or changed dated file " + key)
    require(data["repeat_report"] != data["reference"] and data["repeat_precheck"] != ref["precheck_sha256"]
            and data["gates"] == ref["gates"] and data["firmware"] == ref["firmware"]
            and data["traces"] == [r["trace_sha256"] for r in ref["waveforms"]["rows"]]
            and data["corners"] == ref["route"]["corners"] and data["prechecks"] == 10,
            "missing fresh verification or replay")


def collect(original, original_finish, fresh, work, checkout):
    def git(*cmd):
        return subprocess.check_output(["git", "-C", checkout, *cmd], text=True).strip()
    require(git("rev-parse", "HEAD") == COMMIT and not git("status", "--porcelain"),
            "expected a clean checkout of checkpoint 08")
    require(digest(checkout/"evidence/oe-route.json") == digest(REFERENCE), "wrong baseline")
    original_report = json.loads(REFERENCE.read_text())
    for name, h in {**original_report["sources"], **original_report["chain"]["scripts"]}.items():
        require(digest(ROOT/name) == h, "local verifier input changed " + name)
        require(digest(checkout/name) == h, "wrong frozen source " + name)
    require(oe_review.check_package(original) == oe_review.check_package(fresh), "different flow configuration")
    repeat_path = work/"checks/oe-route.json"
    repeat = json.loads(repeat_path.read_text())
    for record in (original_report, repeat):
        oe_review.validate(record)
    a = raw(original_finish, original_report)
    b = raw(work/"powered/finish", repeat)
    same = {key: rebuild.exact(a/file, b/file) for key, file in EXACT.items()}
    dated = {key: rebuild.dates(a/file, b/file, key) for key, file in rebuild.DATED.items()}
    require({k: p["rebuild"] for k, p in dated.items()} == hashes(repeat), "unrelated delay or mask file")
    left, right = normalized(original_report), normalized(repeat)
    for key in sorted(set(left) | set(right)):
        require(key in left and key in right and left[key] == right[key], "different measured field " + key)
    synthesized = "runs/wokwi/06-yosys-synthesis/tt_um_lanes.nl.v"
    data = dict(commit=COMMIT, manifest=digest(fresh/"source.sha256"), checker=digest(Path(__file__)),
                comparison="clean checkout, same VM and PDK", silicon_signoff=False, reference=digest(REFERENCE),
                synthesis=rebuild.exact(original/synthesized, fresh/synthesized), stages=stages(original, fresh),
                routing=routing_history(work/"guides"), databases=repeat["chain"]["databases"],
                exact=same, dated=dated, semantic_digest=fingerprint(right),
                repeat_report=digest(repeat_path), repeat_precheck=repeat["precheck_sha256"],
                gates=repeat["gates"], firmware=repeat["firmware"], corners=repeat["route"]["corners"],
                prechecks=repeat["route"]["prechecks"], traces=[r["trace_sha256"] for r in repeat["waveforms"]["rows"]])
    validate(data)
    return data


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("original", "original_finish", "fresh", "work", "checkout", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    result = collect(args.original, args.original_finish, args.fresh, args.work, args.checkout)
    args.output.write_text(json.dumps(result, indent=2)+"\n")
    print(result["comparison"], len(result["stages"]), result["exact"]["nl"])
