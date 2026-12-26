"""Run targeted protocol tests on frozen checkpoint 10, independently of the public draw."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from .fetch import HERE
from .rig import WORK, check, oe
from . import receivers, targets, transmitters
from v2.certify import RTL

ROLES = {
    "sdcard_sd": ("target",targets.sdcard_sd),
    "microwire": ("target",targets.microwire),
    "caliper": ("receiver",receivers.caliper),
    "sdq": ("receiver",receivers.sdq),
    "tdm_audio": ("receiver",receivers.tdm_audio),
    "tlc5620": ("transmitter",transmitters.tlc5620),
    "ir_rc6": ("transmitter",transmitters.ir_rc6),
    "xy2-100": ("transmitter",transmitters.xy2_100),
}


def suite(names):
    check(sha256(oe.design().encode()).hexdigest()==RTL,"functional RTL changed")
    WORK.mkdir(exist_ok=True,parents=True)
    roles = {}
    for name in names:
        role,exercise = ROLES[name]
        try:
            row = exercise()
            trace = (WORK/(name+".json")).read_bytes()
            check(sha256((WORK/(name+".bin")).read_bytes()).hexdigest()==row["image_sha256"],
                  "representative firmware differs")
            check(row["messages"]>1 and len(row["controls"])>=2,"insufficient controls")
            row.update(role=role,status="pass",trace_sha256=sha256(trace).hexdigest())
            print(name,role,row["messages"],"passed,",len(row["controls"]),"controls",flush=True)
        except Exception as err:
            row = dict(status="failed",role=role,error=f"{type(err).__name__}: {err}")
            print(name,row["error"],flush=True)
        roles[name] = row
    return dict(rtl_sha256=RTL,roles=roles,
                messages=sum(r.get("messages",0) for r in roles.values()),
                controls=sum(len(r.get("controls",[])) for r in roles.values()))


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("--only",choices=sorted(ROLES),help="run one protocol")
    p.add_argument("--check",action="store_true",help="require the committed evidence to match")
    a = p.parse_args()
    result = suite([a.only] if a.only else ROLES)
    path = WORK/("single.json" if a.only else "results.json")
    oe.save(path,result)
    check(all(r["status"]=="pass" for r in result["roles"].values()),"failed cases in "+str(path))
    if a.check:
        expected = json.loads((HERE/"results.json").read_text())
        if a.only:
            check(result["roles"][a.only]==expected["roles"][a.only],"protocol result drift")
        else:
            check(result==expected,"protocol result drift")
    print(result["messages"],"scored units and",result["controls"],"additional controls")


if __name__=="__main__":
    main()
