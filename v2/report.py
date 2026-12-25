"""Audit the measured design and render a self-contained local engineering dashboard."""
import argparse
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from .physical import ROOT, audit, digest, fixed_rtl, NAMES
from .qualify import model_inputs
from .sim import RTL

EVIDENCE=ROOT/"evidence"


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def read(name):
    return json.loads((EVIDENCE/(name+".json")).read_text())


def check_sources(mapping):
    for name,h in mapping.items():
        p=(ROOT/name).resolve()
        need(ROOT in p.parents and p.is_file() and digest(p)==h,"stale or absent input "+name)


def validate():
    check_sources(json.loads((ROOT/"reference.lock.json").read_text())["sha256"])
    q=read("qualification")
    check_sources(q["rtl"])
    need(q["complete"] and q["model"]==model_inputs() and q["design"]=="V2 legacy mode","incomplete application sweep")
    need(len(q["cases"])==len({(c["tier"],c["name"]) for c in q["cases"]})==327,"case coverage")
    need([g["groups"] for g in q["groups"]]==[1,2,3],"group coverage")
    final=q["groups"][-1]
    need(final["eligible"] and not final["mismatches"] and final["counts"]["required"]=={"pass":209}
         and final["counts"]["explicit"]=={"pass":7},"mandatory regression")
    for h in read("host"):
        check_sources(h["sources"])
        need(h["directed"]["blocked"]["first_loss"]==25 and len(h["directed"]["free"]["records"])==5,"I-244")
    check_sources(read("noise")["sources"])
    b=read("baseline")
    check_sources(b["sources"])
    check_sources(b["v2"]["sources"])
    t=read("turnaround")
    need(t["rtl"]=={p.name:digest(p) for p in RTL} and t["full"] and t["judge_controls"]==12,"turnaround provenance")
    required={(v,k,j) for v in NAMES for k in (1,2,4)
              for j in ("echo","xor","state","register","lookup","mixed")
              if (v,j)!=("fused","mixed")}
    need(len(t["rows"])==len(required) and {(r["variant"],r["lanes"],r["job"]) for r in t["rows"]}==required,"turnaround coverage")
    for r in t["rows"]:
        need(r["frames"]==(1024 if r["lanes"]==4 else 8*r["lanes"]) and
             r["worst_observed"]<=r["worst_clocks"]<r["min_gap"],"missed deadline")
        if r["variant"]=="extended" and r["lanes"]==4 and r["job"]!="mixed":
            need(r["min_gap"]==r["max_gap"]==4 and r["worst_observed"]==3,"tight coverage")
    f=read("formal")
    need(f["rtl_sha256"]==digest(ROOT/"v2/rtl/reaction.sv") and
         f["harness_sha256"]==digest(ROOT/"formal/reaction.sv") and
         f["script_sha256"]==digest(ROOT/"formal/check.py") and f["complete"] and
         len(f["checks"])==7 and all(c["bounded"] and c["mutation_rejected"] for c in f["checks"].values()),"formal controls")
    need(audit(EVIDENCE/"physical.json",EVIDENCE/"physical-timing.json")==15,"physical coverage")
    c=read("challenge")
    net,=(r for r in read("physical")["rows"] if r["architecture"]=="extended" and r["groups"]==3)
    windows=read("physical-windows")
    need(windows["netlist_sha256"]==c["gates"]["netlist_sha256"]==net["netlist_sha256"] and
         windows["checker_sha256"]==digest(ROOT/"physical/pin_windows.py"),"pin timing provenance")
    need(c["rtl_sha256"]==net["rtl_sha256"] and c["profile_sha256"]==digest(ROOT/"examples/tidal.json")
         and c["independent_frames"]==8 and c["variable_frames"]==512 and c["gates"]["frames"]==84,"new protocol coverage")
    return net


def table(headers,rows):
    head="".join("<th>"+escape(h)+"</th>" for h in headers)
    body="".join("<tr>"+"".join("<td>"+escape(str(cell))+"</td>" for cell in row)+"</tr>" for row in rows)
    return '<div class="scroll"><table><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table></div>'


def render():
    net=validate()
    q=read("qualification")
    t=read("turnaround")
    p=read("physical")
    f=read("formal")
    c=read("challenge")
    b=read("baseline")
    noise=read("noise")
    timing=read("physical-timing")["rows"]
    designs=[]
    for row in p["rows"]:
        v,g=row["architecture"],row["groups"]
        times=timing[f"{v}-g{g}"]["corners"].values()
        designs.append([v.upper() if v=="s13" else v.title(),g,row["flops"],
                        f'{row["logic_um2"]:,.0f}',f'{row["estimated_total_um2"]:,.0f}',
                        f"{min(a['setup_ns'] for a in times):+.3f}",f"{min(a['hold_ns'] for a in times):+.3f}"])
    def latency(v,job):
        r=next((r for r in t["rows"] if r["lanes"]==4 and r["variant"]==v and r["job"]==job),None)
        return r["worst_observed"] if r else "—"
    a=table(["Design","Echo","XOR","Sum","Register","Lookup","Mixed"],
            [[v.title(),*[latency(v,j) for j in ("echo","xor","state","register","lookup","mixed")]] for v in NAMES])
    a+='<h2>How many groups fit the firmware?</h2>'+table(["Extended","Required","Unmapped","Explicit alarms","Optional","Clocks checked"],
        [[str(x["groups"])+" groups",str(x["counts"]["required"]["pass"])+" / 209",x["counts"]["required"].get("unsupported",0),
          x["counts"]["explicit"].get("pass",0),x["counts"]["optional"].get("pass",0),f'{x["checked_clocks"]:,}'] for x in q["groups"]])
    a+='<h2>Mapped area and timing</h2><p>Area in µm². Setup and hold are the worst slack in ns across three ideal-clock corners. Negative hold needs physical repair.</p>'
    a+=table(["Design","Groups","Flops","Logic","With SRAM","Setup","Hold"],designs)
    e=table(["Qualification","State","Evidence"],[
        ["Legacy workloads","Passed","209 / 209 required, 7 / 7 explicit initializations"],
        ["Concurrent workloads","Optional",str(q["groups"][-1]["counts"]["optional"].get("pass",0))+" / 104"],
        ["Original ambiguous sensor inputs","Open","7 incompatible starting states"],
        ["First-bit deadline","Passed","5,120 frames at gap 4 on Extended"],
        ["Host scheduling","Passed","4 records delivered and loss detected on clock 25"],
        ["Unfamiliar 13-bit frame","Passed","8 independent vectors, unchanged hardware"],
        ["Variable-length frames","Passed","512 transactions over 128 length pairs"],
        ["Gate replay","Passed",str(c["gates"]["frames"])+" zero-delay frames"],
        ["Physical signoff","Open","Routed timing and output-enable ordering required"]])
    e+='<h2>Matched pin tests</h2><p>Worst first correct bit in chip clocks, measured at the same sample edges. Both trials share a digital clocked interface.</p>'
    e+=table(["Workload","V1","V1 optimized","V2 Extended"],[[j.title(),b["summary"][j]["worst_correct"],
        b["summary"][j+"_early"]["worst_correct"],b["v2"]["summary"][j]["worst_correct"]] for j in ("strobe","xor")])
    e+='<h2>Noise sensitivity</h2><p>60 MHz reference traffic. The four-sample filter is a separate testbench experiment. Failures include missed ACK deadlines.</p>'
    def score(d):
        return f'{d["passed"]:,} / {d["total"]:,}'
    e+=table(["Clocks per bit","Input path","Clean","Isolated spikes","Near an edge"],
        [[s["clocks_per_bit"],label,*[score(s[k][j]) for j in ("clean","alone","edge")]]
         for s in noise["suites"] for k,label in (("raw","Direct"),("external_filter","External filter"))])
    e+='<h2>Bounded properties</h2>'+table(["Property","Depth in clocks","Deliberate fault"],
        [[k.title(),v["depth"],"Detected"] for k,v in f["checks"].items()])
    links=" · ".join(f'<a href="../evidence/{p.name}">{escape(p.stem)}</a>' for p in sorted(EVIDENCE.glob("*.json")))
    return (ROOT/"docs/template.html").read_text().replace("{{designs}}",a).replace("{{evals}}",e).replace(
        "{{sources}}",links).replace("{{frames}}",f'{t["frames"]:,}').replace("{{hash}}",net["rtl_sha256"][:12])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    page=render()
    dest=ROOT/"docs/report.html"
    if args.check:
        need(page==dest.read_text(),"refresh docs/report.html")
        print("Source and coverage checks passed. Physical acceptance remains separate.")
    else:
        dest.write_text(page)
