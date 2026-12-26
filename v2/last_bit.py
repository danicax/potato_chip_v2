"""Paired edge-to-drive tests. Only the final request bit distinguishes the inputs."""
from argparse import ArgumentParser
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import subprocess

from experiments import registered_oe as oe
from physical import timed_gls as gls
from v2 import pin_judge, position
from v2.bench import Wire
from v2.builder import Action, Rules, compile_profile
from v2.physical import ROOT, digest

check = oe.require
WORK = ROOT / "build/last-bit"
RECORD = ROOT / "docs/last-bit.json"


def profile():
    frame = replace(position.profile(False).frame, lsb=False)
    return compile_profile(frame, Rules(choose=(64,64),
        otherwise=Action(mask=127,add=True,update=True),
        matched=Action(mask=127,xor=128,add=True,update=True)), fallback="state")


def cases(small=False):
    # Each prefix has one pair crossing the carry into bit 7 and one wrapping
    # from FF to 00. Sources of randomness, resets and setup are shared.
    for prefix in range(64):
        for end in (127,255):
            for phase in range(4):
                if small and (prefix,end,phase) not in ((0,127,0),(63,255,3)):
                    continue
                delta = (prefix << 1) - (128 if prefix >= 32 else 0)
                before = (end-delta) & 255
                yield before,prefix,end,phase


def pair(program, before, prefix, end, phase):
    wires = []
    for last in (0,1):
        w = Wire(program)
        # Reach the same prior position through ordinary wire commands.
        state = 0
        while state != before:
            distance = ((before-state+128) % 256)-128
            step = max(-64,min(63,distance))
            state = (state+step)&255
            w.send(step & 127,state,4)
        w.send((prefix<<1)|last,(end+last)&255,4,phase)
        t = w.transactions[-1].start
        # Restrict the changed input to the last bit, from one clock before
        # its falling edge through one after it. All other samples agree.
        for i in range(t-4,t+4):
            w.stream[3*i+1] &= ~4
            if t-1 <= i <= t+1:
                w.stream[3*i+1] |= last<<2
        # A correct reply can hide a dropped write. Read the state back
        # before the next reset, using the same zero command on both arms.
        w.send(0,(end+last)&255,4)
        wires.append(w)
    a,b = wires
    check(a.t==b.t and [i for i,(x,y) in enumerate(zip(a.stream,b.stream)) if x!=y]
          == [3*i+1 for i in range(t-1,t+2)], "inputs differ outside final bit")
    check((t-a.boot)%4==phase, "wrong lane phase")
    return wires


def grade(wires, raw):
    first = []
    start = 0
    for w in wires:
        stop = start+len(w.stream)
        result = raw[start:stop]
        position.ownership(w,result)
        pins = list(zip(result[::3],result[1::3]))
        for t in w.transactions:
            latency = pin_judge.check(pins,t.start,t.captures,t.end,t.expected,5,False)
            check(latency==3 and result[3*t.end+2]==3, "late drive or sticky error")
        target = w.transactions[-2]
        first.append(pins[target.start+3][0]>>5 & 1)
        start = stop
    check(start==len(raw) and len(first)%2==0 and
          all(a!=b for a,b in zip(first[::2],first[1::2])), "first bit did not flip")


def run(small=False):
    program = profile()
    rows = list(cases(small))
    wires = [w for row in rows for w in pair(program,*row)]
    stream = b"".join(w.stream for w in wires)
    raw = subprocess.check_output([oe.rtl_exe()],input=stream,timeout=90)
    grade(wires,raw)
    result = dict(pairs=len(rows),frames=sum(len(w.transactions) for w in wires),
                  launches=len(wires),readbacks=len(wires),clocks=len(stream)//3,first_drive=3,
                  stimulus_sha256=sha256(stream).hexdigest(),outputs_sha256=sha256(raw).hexdigest())
    return result,stream,raw


def timed():
    # Reuse exactly the compiled checkpoint 10 gate design from make timed.
    saved = oe.read(gls.WORK/"report.json")
    gls.validate(saved)
    check(saved==oe.read(gls.RECORD), "unverified timing build")
    joint = oe.read(gls.JOINT)
    report,stream,raw = run(small=True)
    report["runs"] = []
    for corner,col in gls.TRIALS:
        work = gls.WORK/corner/"last-bit"
        work.mkdir(exist_ok=True)
        gls.prepare(work,stream)
        with (work/"run.log").open("w") as log:
            subprocess.run(["vvp","../run"],cwd=work,check=True,timeout=360,
                           stdout=log,stderr=subprocess.STDOUT)
        row = gls.grade(stream,raw,(work/"out").read_text().splitlines(),
                        (work/"events").read_text().splitlines(),gls.arrivals(joint,corner,col))
        report["runs"].append(dict(corner=corner,**row))
        print(corner,row["events"],"output events",flush=True)
    return report


def main():
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--timed",action="store_true")
    cli.add_argument("--check",action="store_true")
    args = cli.parse_args()
    WORK.mkdir(exist_ok=True,parents=True)
    program = profile()
    (WORK/"msb.bin").write_bytes(program.image)
    rtl,_,_ = run()
    print(rtl,flush=True)
    report = dict(source=digest(Path(__file__)),rtl=sha256(oe.design().encode()).hexdigest(),
                  image=sha256(program.image).hexdigest(),full=rtl)
    check(report["rtl"]==oe.read(gls.RECORD)["rtl"],"wrong chip")
    if args.timed:
        report["timed"] = timed()
    oe.save(WORK/"report.json",report)
    if args.check:
        expected = oe.read(RECORD)
        if not args.timed:
            expected.pop("timed")
        check(report==expected, "changed last-bit results")


if __name__=="__main__":
    main()
