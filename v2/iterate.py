"""Evaluate each size on silicon-facing pins. Persist rejections before ranking."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from .bench import measure
from .builder import VARIANTS
from .physical import digest, fixed_rtl
from .sim import ROOT, RTL
from .qualify import model_inputs
from .report import need, check_sources
from .pin_judge import selftest

JOBS=("echo","xor","state","register","lookup")
WORK=ROOT/"build"
EVIDENCE=ROOT/"evidence"


def read(path):
    return json.loads(path.read_text())


def rank(samples, q, maps):
    """A faster but unsupported firmware image cannot win a comparison."""
    required={(v,g) for v in VARIANTS for g in (1,2,3)}
    grouped=defaultdict(dict)
    for row in samples:
        key=row["variant"],row["groups"]
        need(key in required and row["job"] in JOBS and row["job"] not in grouped[key],"unknown or duplicate sample")
        need(row["lanes"]==4 and row["frames"]==32 and row["best_observed"]>=3
             and row["worst_observed"]<row["min_gap"],"partial or invalid timing sample")
        grouped[key][row["job"]]=row["worst_observed"]
    need(set(grouped)==required and all(set(v)==set(JOBS) for v in grouped.values()),"missing measured workload")
    coverage={g["groups"]:g for g in q["groups"]}
    need(q["complete"] and q["design"]=="V2 legacy mode" and q["hz"]==48_000_000
         and len(q["groups"])==3 and set(coverage)=={1,2,3},"missing legacy evidence")
    by_key={(r["architecture"],r["groups"]):r for r in maps["rows"]}
    need(len(by_key)==len(maps["rows"])==15 and required<=set(by_key),"missing map")
    candidates=[]
    for v,g in sorted(required):
        group=coverage[g]
        m=by_key[(v,g)]
        need(m["rtl_sha256"]==sha256(fixed_rtl(v,g).encode()).hexdigest(),"stale mapped design")
        costs=grouped[v,g]
        worst=max(costs.values())
        reasons=[]
        if worst>3:
            reasons.append("misses four-clock first capture on at least one local program")
        if v!="extended":
            reasons.append("fixed framing cannot run the independent 13-bit program")
        if not group["eligible"]:
            reasons.append("legacy images require more groups or fail their peer checks")
        # Legacy qualification runs only on Extended. The smaller variants are
        # ruled out by their own measured latency or framing limitations first.
        candidates.append(dict(variant=v,groups=g,latency=costs,worst=worst,
            required_passes=group["counts"]["required"].get("pass",0) if v=="extended" else None,
            logic_um2=m["logic_um2"],estimated_total_um2=m["estimated_total_um2"],
            rtl_sha256=m["rtl_sha256"],rejected=reasons))
    candidates.sort(key=lambda x:(bool(x["rejected"]),x["worst"],x["estimated_total_um2"],x["variant"]))
    return candidates


def evaluate(folder, archived=False):
    source={str(p.relative_to(ROOT)):digest(p) for p in RTL}
    need(selftest()==12,"judge controls failed")
    maps=read(folder/("physical.json" if archived else "physical/results.json"))
    q=read(folder/"qualification.json")
    check_sources(q["rtl"])
    need(q["model"]==model_inputs(),"stale model")
    timing=read(folder/"turnaround.json")
    need(timing["full"] and timing["judge_controls"]==12 and timing["rtl"]=={p.name:digest(p) for p in RTL},"stale timing sweep")
    formal=read(folder/"formal.json")
    need(formal["complete"] and formal["rtl_sha256"]==digest(ROOT/"v2/rtl/reaction.sv")
         and len(formal["checks"])==7 and all(x["bounded"] and x["mutation_rejected"] for x in formal["checks"].values()),"formal evidence")
    new=read(folder/"challenge.json")
    need(new["independent_frames"]==8 and new["variable_frames"]==512 and new["gates"]["frames"]==84,"missing gate coverage")
    mapped,=(r for r in maps["rows"] if r["architecture"]=="extended" and r["groups"]==3)
    need(new["gates"]["netlist_sha256"]==mapped["netlist_sha256"] and new["rtl_sha256"]==mapped["rtl_sha256"],"stale gate replay")
    for h in read(folder/"host.json"):
        check_sources(h["sources"])
        need(h["directed"]["blocked"]["first_loss"]==25,"loss control")
    noise=read(folder/"noise.json")
    check_sources(noise["sources"])
    need(len(noise["suites"])==2 and all(s["raw"]["clean"]["passed"]==465 for s in noise["suites"]),"clean traffic regression")
    baseline=read(folder/"baseline.json")
    check_sources(baseline["sources"])
    check_sources(baseline["v2"]["sources"])
    samples=[]
    for g in (1,2,3):
        for v in VARIANTS:
            for j in JOBS:
                samples.append(measure(v,j,lanes=4,groups=g))
            print(g,v,"complete",flush=True)
    result=rank(samples,q,maps)
    need(source=={str(p.relative_to(ROOT)):digest(p) for p in RTL},"RTL changed during cycle")
    winner=next((r for r in result if not r["rejected"]),None)
    observed={j:baseline["summary"][j+"_early"]["worst_correct"]-r["worst_correct"]
              for j,r in baseline["v2"]["summary"].items()}
    return dict(complete=True,level="integrated RTL, plus mapped area",select_for_layout=(
        None if winner is None else f'{winner["variant"]}-g{winner["groups"]}'),
        signoff=False,rtl=source,matched_gain_clocks=observed,
        frames=sum(r["frames"] for r in samples),candidates=result,
        next_checks=["routed setup and hold","data before output enable","unfiltered I2C input spikes",
                     "independent rebuild and post-route replay"])


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--archived",action="store_true",help="reuse source-checked heavy tests, rerun every size at pins")
    p.add_argument("--output",type=Path,default=WORK/"iteration.json")
    a=p.parse_args()
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text('{"complete":false}\n')
    report=evaluate(EVIDENCE if a.archived else WORK,a.archived)
    a.output.write_text(json.dumps(report,indent=2)+"\n")
    print("Selected for physical evaluation",report["select_for_layout"])
    if not report["select_for_layout"]:
        raise SystemExit(1)


if __name__=="__main__":
    main()
