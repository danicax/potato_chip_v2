"""Collect and review the first and repaired routes without promoting an electrical failure."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree
from physical import review, verify_route as vr
from physical.eco import connectivity
from v2.gate_matrix import inputs, replay
from v2.physical import ROOT, digest
from v2.report import need

ELECTRICAL = {"design__max_" + name + "_violation__count" for name in ("slew", "cap", "fanout")}
FILES = ("physical/eco/repair.tcl", "physical/eco/run.sh", "physical/eco/finish.sh",
         "physical/eco/assess.sh", "physical/eco/connectivity.py", "physical/collect.py")


def collect(base, wires, gates, repaired):
    final = base/"runs/wokwi/final"
    metrics = review.read(final/"metrics.json")
    variant = review.read(base/"variant.json")
    # The original audit ends at metrics(), after checking the foundry evidence.
    # Only a known electrical failure may be archived as an adverse control.
    failed = {k:metrics[k] for k in vr.COUNTS if metrics[k] != 0}
    try:
        checked = vr.verify(base)
    except ValueError as error:
        if repaired or str(error) not in ELECTRICAL or set(failed) != ELECTRICAL:
            raise
        checked = None
    if repaired:
        need(checked and not failed, "repaired route failed")
    else:
        need(checked is None and set(failed) == ELECTRICAL, "lost the original counterexample")
    names = (("nl","nl.v"),("gds","gds"),("lef","lef"))
    hashes = {k:digest(final/k/("tt_um_lanes."+ext)) for k,ext in names}
    corners = {name:{k+"_ns":metrics[f"timing__{k}__ws__corner:{name}"] for k in ("setup","hold")}
               for name in vr.CORNERS}
    results = ElementTree.parse(base/"check/precheck.xml").findall(".//testcase")
    window = review.read(wires)
    need(digest(final/"spef/nom/tt_um_lanes.nom.spef")==window["spef_sha256"], "wrong SPEF")
    evidence = dict(variant=variant, hashes=hashes, corners=corners, prechecks=sorted(r.get("name") for r in results),
                    precheck_sha256=digest(base/"check/precheck.xml"), counts={k:metrics[k] for k in vr.COUNTS},
                    die=metrics["design__die__bbox"], macros=metrics["design__instance__count__class:macro"],
                    metrics_sha256=digest(final/"metrics.json"), route_checks_passed=bool(checked),
                    supplies=["VPWR","VGND"], sources=review.sources(), gates=review.read(gates),
                    pin_margins=review.window_margins(window), silicon_signoff=False, independent_rebuild=False)
    check(evidence,window,repaired)
    return evidence


def check(data, window, repaired):
    review.validate(data,window,data)
    need(data["route_checks_passed"] is repaired and data["die"]=="0.0 0.0 1724.16 710.64"
         and data["macros"]==3 and data["supplies"]==["VPWR","VGND"]
         and data["prechecks"]==sorted(vr.CHECKS),"wrong physical controls")
    need(set(data["corners"])==set(vr.CORNERS) and all(
        set(c)=={"setup_ns","hold_ns"} and all(0<x<21 for x in c.values()) for c in data["corners"].values()),
        "bad extracted slack")
    counts=data["counts"]
    need(set(counts)==set(vr.COUNTS) and all(type(x) is int and x>=0 for x in counts.values()),"invalid counts")
    need({k for k,v in counts.items() if v}==(set() if repaired else ELECTRICAL),"physical violation mismatch")
    need(data["gates"]["stimulus_sha256"]==sha256(b"".join(w.stream for w in inputs())).hexdigest(),"wrong vectors")
    margins=data["pin_margins"]
    if repaired:
        need(all(x["negative_turn_on"]==0 and x["worst_turn_on_ns"]>0 and
                 x["worst_held_release_ns"]>0 for x in margins),"unresolved output bounds")
    else:
        need(any(x["negative_turn_on"] for x in margins),"missing baseline ordering risk")


def validate(data, windows):
    need(data["scripts"]=={key:digest(ROOT/key) for key in FILES},"stale repair")
    for name in ("original","repaired"):
        check(data[name],windows[name],name=="repaired")
    logic=data["connectivity"]
    need(logic["original_sha256"]==data["original"]["hashes"]["nl"] and
         logic["repaired_sha256"]==data["repaired"]["hashes"]["nl"] and
         logic["checker_sha256"]==digest(Path(connectivity.__file__)) and
         logic["added"]=={"sg13cmos5l_buf_4":4, "sg13cmos5l_buf_8":3, "sg13cmos5l_dlygate4sd3_1":36}
         and (logic["nets"],logic["terminals"])==(38681,114658),"terminal comparison mismatch")


def main():
    ap=ArgumentParser(description=__doc__)
    for field in ("original","repaired","original_replay","repaired_replay","dest"):
        ap.add_argument(field,type=Path)
    ap.add_argument("--run-gates",action="store_true",help="regenerate both gate captures before comparison")
    args=ap.parse_args()
    bundles=[args.original,args.repaired]
    replays=[args.original_replay,args.repaired_replay]
    if args.run_gates:
        for base,r in zip(bundles,replays):
            r.mkdir(parents=True,exist_ok=True)
            result=replay((base/"runs/wokwi/final/nl/tt_um_lanes.nl.v").resolve(),
                          "zero-delay final gate replay, behavioral SRAM")
            (r/"gates.json").write_text(json.dumps(result,indent=2)+"\n")
    names=["original","repaired"]
    data={name:collect(base,r/"windows/windows.json",r/"gates.json",name=="repaired")
          for name,base,r in zip(names,bundles,replays)}
    windows={name:review.read(r/"windows/windows.json") for name,r in zip(names,replays)}
    data["connectivity"]=connectivity.compare(*(b/"runs/wokwi/final/nl/tt_um_lanes.nl.v" for b in bundles))
    data["scripts"]={key:digest(ROOT/key) for key in FILES}
    validate(data,windows)
    args.dest.mkdir(exist_ok=True,parents=True)
    for name,d in (("route",data),("route-windows",windows)):
        (args.dest/(name+".json")).write_text(json.dumps(d,indent=2)+"\n")
    print("Both routes checked against original files, clocks, replay and pin reports.")


if __name__=="__main__":
    main()
