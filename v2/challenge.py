"""Post-freeze profile, pin timing margins and four-state mapped gate replay."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess
from .builder import Action, Frame, Rules, compile_profile, example
from .bench import Wire
from .sim import ROOT, RAM, RTL
from .physical import fixed_rtl, digest
from . import pin_judge

SPEC = ROOT/"examples/tidal.json"
FROZEN = "c88e18fbce212405e4072ca629600311969ce07774bd537f48bbc958c9aa1a87"


def tidal():
    d = json.loads(SPEC.read_text())
    f = Frame(tuple(d["pins"]),d["input_bits"],d["output_bits"],d["falling"],
              d["lsb"],d["active_high"],d["open_drain"])
    r = Rules(choose=(d["mask"],d["tag"]),otherwise=Action(xor=d["k0"]),
              matched=Action(xor=d["k1"],add=True,update=True))
    w = Wire(compile_profile(f,r))
    for i,(x,y) in enumerate(d["vectors"]):
        w.send(x,y,4+i%5,i%4)
    return w


def extended_profiles():
    """Sweep all supported lengths and both orderings. Every value crosses real pins."""
    rng=random.Random(551)
    for n in range(1,17):
        for m in range(1,9):
            f=Frame(pins=tuple(rng.sample(range(7),4)),rx_bits=n,tx_bits=m,
                    falling=bool(n&1),lsb=bool(m&1),select_high=bool(n&2),
                    open_drain=bool(m&2),glitch_filter=bool(n&4))
            w=Wire(compile_profile(f,Rules(matched=Action(xor=0x4d)),earliest_capture=8))
            for phase in range(4):
                x=rng.randrange(1<<n)
                w.send(x,(x^0x4d)&((1<<m)-1),8+rng.randrange(9),phase,period=16)
            yield w


def firmware_frames():
    for job in ("echo","xor","state","register","lookup","mixed"):
        w=Wire(example(job))
        old=0
        for i,x in enumerate((0,255,128,0x55,1,0x7f,0xa5,0xcc)):
            if job=="state":
                old=(old+x)&255
                y=old
            elif job=="register":
                if x&128:
                    old=x&127
                    y=old
                else:
                    y=(x+old)&255
            elif job=="lookup" or (job=="mixed" and x>=128):
                y=((x&15)*73+41)&255
            else:
                y=x if job=="echo" else x^165
            w.send(x,y,16 if job=="mixed" else 4,i%4)
        yield w


def margins():
    # The judge remains at the peer. Only the signals arriving at the chip
    # and the time at which the peer sees its outputs are delayed.
    rows=[]
    for period in (16,24):
        for filt in (False,True):
            for gap in (4,6,8,12):
                for din,dout,skew in ((0,0,0),(1,1,0),(1,1,1),(2,2,1)):
                    w=Wire(example("xor",frame=Frame(glitch_filter=filt)))
                    for i,b in enumerate(range(0,256,17)):
                        w.send(b,b^165,gap,i%4,period=period)
                    raw=bytes(w.stream[1::3])
                    for i in range(w.boot+8,w.t):
                        # Skew data only. Preserve the select and clock edges.
                        w.stream[3*i+1]=(raw[i-din]&~1)|(raw[i-din-skew]&1)
                    pins,status=w.run()
                    if dout:
                        pins=[(0,0)]*dout+pins[:-dout]
                    good=0
                    errors={}
                    for tr in w.transactions:
                        try:
                            pin_judge.check(pins,tr.start,tr.captures,tr.end,tr.expected)
                            if status[tr.end]!=3:
                                raise ValueError("status: hardware reported a fault")
                            good+=1
                        except ValueError as e:
                            kind=str(e).split(":")[0]
                            errors[kind]=errors.get(kind,0)+1
                    rows.append(dict(period=period,filter=filt,gap=gap,inward=din,outward=dout,
                                     data_skew=skew,passed=good,total=len(w.transactions),errors=errors))
    if rows[0]["passed"]!=16 or rows[1]["passed"]!=0 or any(x["passed"]!=16 for x in rows if x["gap"]==12 and x["period"]==24):
        raise ValueError("timing controls failed")
    return rows


def gates(wires,netlist):
    """Run the same digital traces at zero-delay mapped gates with modeled SRAM."""
    folder=ROOT/"build/gatecheck"
    folder.mkdir(parents=True,exist_ok=True)
    src=ROOT/".tools"
    exe=folder/"run"
    commands = ["iverilog","-g2012","-s","gatecheck","-o",exe,ROOT/"tests/gatecheck.sv",
                src/"sg13cmos5l_udp.v",src/"sg13cmos5l_stdcell.v",RAM,netlist]
    subprocess.run(commands,check=True)
    stream=b"".join(w.stream for w in wires)
    with (folder/"input").open("w") as fh:
        for ui,uio,ctrl in zip(stream[::3],stream[1::3],stream[2::3]):
            fh.write(f"{ctrl:02x}{uio:02x}{ui:02x}\n")
    subprocess.run(["vvp",exe],check=True,cwd=folder)
    lines=(folder/"out").read_text().splitlines()
    if len(lines)*3!=len(stream):
        raise ValueError("gate capture is truncated")
    offset=0
    for w in wires:
        pins,status=[],[]
        rtl,reference=w.run()
        for i,line in enumerate(lines[offset:offset+w.t]):
            if i<w.boot:
                # No drive on reset, during transfer, or at START. The very
                # first sample precedes the first synchronous reset edge.
                if i and line.split()[:2]!=["00000000","00000000"]:
                    raise ValueError(f"drive before boot at {offset+i}: {line}")
                pins.append((0,0))
                status.append(0)
                continue
            value,oe,host=(int(x,2) for x in line.split())
            if (oe,oe&value,host)!=(rtl[i][1],rtl[i][0]&oe,reference[i]):
                raise ValueError(f"gate mismatch at {offset+i}")
            pins.append((value,oe))
            status.append(host)
        w.judge(pins,status)
        offset+=w.t
    return dict(netlist_sha256=digest(netlist),clocks=offset,frames=sum(len(w.transactions) for w in wires),
                level="zero-delay mapped gates, behavioral SRAM")


def run(mapped=False, map_report=None):
    source_hash=sha256(fixed_rtl("extended",3).encode()).hexdigest()
    if pin_judge.selftest()!=12:
        raise ValueError("wire judge calibration failed")
    w=tidal()
    w.judge(*w.run())
    cases=list(extended_profiles())
    for case in cases:
        case.judge(*case.run())
    report=dict(level="integrated RTL",rtl_sha256=source_hash,
                original_freeze=FROZEN,unchanged_since_challenge=source_hash==FROZEN,
                profile_sha256=digest(SPEC),independent_frames=len(w.transactions),
                length_pairs=len(cases),variable_frames=sum(len(x.transactions) for x in cases),
                margins=margins())
    if mapped:
        net=ROOT/"build/physical/extended-g3/mapped.v"
        measured=json.loads((net.parent/"stats.json").read_text())["design"]
        if not measured["area"] or digest(net.parent/"project.sv")!=source_hash:
            raise ValueError("map sources differ")
        evidence=json.loads((map_report or ROOT/"evidence/physical.json").read_text())
        row,=(r for r in evidence["rows"] if r["architecture"]=="extended" and r["groups"]==3)
        if row["rtl_sha256"]!=source_hash or row["netlist_sha256"]!=digest(net):
            raise ValueError("mapped evidence is stale")
        report["gates"]=gates([w,*firmware_frames(),*cases[::19]],net)
    return report


if __name__=="__main__":
    ap=ArgumentParser()
    ap.add_argument("--mapped",action="store_true")
    ap.add_argument("--output",type=Path)
    ap.add_argument("--map-report",type=Path,help="use the live synthesis report for this iteration")
    args=ap.parse_args()
    result=run(args.mapped,args.map_report)
    if args.output:
        args.output.parent.mkdir(exist_ok=True,parents=True)
        args.output.write_text(json.dumps(result,indent=2)+"\n")
    print({k:v for k,v in result.items() if k!="margins"})
