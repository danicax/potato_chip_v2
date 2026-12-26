"""A stateful register in the reaction engine, with simultaneous USB observation."""
from argparse import ArgumentParser
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import subprocess

from chip import asm, host
from evals import usb_wire as usb
from experiments import registered_oe as oe
from v2 import pin_judge, usb_monitor, usb_eval
from v2.bench import Wire
from v2.builder import Action, Frame, Rules, compile_profile
from v2.physical import ROOT, digest

SPEC = ROOT/"examples/position.json"
RECORD = ROOT/"evidence/position.json"
WORK = ROOT/"build/position"
check = oe.require


def profile(background=True, firmware=False):
    frame = Frame(pins=(2,3,4,5),rx_bits=7,tx_bits=8,falling=True,lsb=True,select_high=True)
    # Positive and negative deltas use different transforms before the add.
    rules = Rules(choose=(64,64), otherwise=Action(mask=127,add=True,update=True),
                  matched=Action(mask=127,xor=128,add=True,update=True))
    p = compile_profile(frame, None if firmware else rules, lanes=4,
                        earliest_capture=12 if firmware else 4, fallback="state")
    if not background:
        return p
    # Keep the image builder's G0 profile and handler. Use unmodified G1/G2
    # assembler sections for the two other groups. Each runs one lane.
    blob = asm.image(["dm","dp"], ["sleep 1",usb_monitor.DECODER,usb_monitor.OBSERVER])
    first = 9 + 4*blob[8]
    check(blob[6:8] == bytes([0,0]) and blob[first:first+2] == bytes([1,0])
          and not blob[5] and p.image[5] == 3, "unexpected assembler header")
    return replace(p, image=p.image+blob[first:])


def ownership(w, raw):
    """Grade every enable sample, including boot, incomplete requests and idle."""
    check(len(raw) == len(w.stream), "truncated DUT trace")
    expected = bytearray(w.t)
    for t in w.transactions:
        # All frames here have an 8-clock bit cell. The final falling edge
        # incl. the last captured bit before an abort is followed by a rising
        # edge or deselection four clocks later. Allow three clocks to release.
        first = t.start + 3
        release = t.captures[-1] + 4 + 3
        check(first < release <= t.end, "invalid reply window")
        expected[first:release] = bytes([1 << 5]) * (release-first)
    enables = raw[1::3]
    if enables != expected:
        i = next(i for i,(a,b) in enumerate(zip(enables,expected)) if a!=b)
        raise ValueError(f"ownership at clock {i}: {enables[i]:02x} != {expected[i]:02x}")


def judge(w, raw, abort=False):
    ownership(w,raw)
    pins = list(zip(raw[::3], raw[1::3]))
    latencies = []
    for t in w.transactions:
        latencies.append(pin_judge.check(pins,t.start,t.captures,t.end,t.expected,5,True))
    check(latencies == [3]*len(w.transactions), "stateful path changed latency")
    if abort:
        check(raw[-1] == 0x43, "missing or unexpected abort status")
    return pins


def simulate(w):
    return subprocess.check_output([oe.rtl_exe()],input=w.stream,timeout=60)


def interruptions():
    spec = oe.read(SPEC)
    check(spec["netlist_sha256"] == oe.read(ROOT/"evidence/joint-final.json")["route"]["hashes"]["nl"],
          "different post-freeze baseline")
    w = Wire(profile(False))
    for cmd,reply in spec["hex_vectors"]:
        w.send(int(cmd,16), int(reply,16), 4)
    # Hold select after the final vector. Sixteen surplus falling edges
    # carry ones, enough to accept a second delta (-1) and drive a reply.
    del w.stream[-3*12:]
    for _ in range(16):
        w.tick(w.state(0,1),4)
        w.tick(w.state(1,1),4)
    w.tick(n=12)
    w.send(0,0x89,4)
    # Six command bits do not commit. A complete command followed by only
    # three reply bits must commit exactly once. No resets between cases.
    w.send(0x3f,0,4)
    tr = w.transactions.pop()
    del w.stream[3*(tr.start-4):]
    w.tick(n=16)
    first_cut = w.t-1
    w.send(0,0x89,4)
    w.send(1,0x8a,4)
    tr = w.transactions.pop()
    del w.stream[3*(tr.captures[2]+4):]
    w.tick(n=16)
    w.transactions.append(replace(tr,captures=tr.captures[:3],expected=tr.expected & 7,end=w.t-1))
    w.send(0,0x8a,4)
    return w,first_cut


def frozen_cases():
    w,first_cut = interruptions()
    n = len(oe.read(SPEC)["hex_vectors"])
    raw = simulate(w)
    pins = judge(w,raw,True)
    check(all(raw[t.end*3+2]==3 for t in w.transactions[:n+1]), "fault before cuts")
    check(raw[first_cut*3+2] == 0x43 and all(raw[t.end*3+2]==0x43 for t in w.transactions[n+1:]),
          "abort flag missing or unexpected fault")
    return dict(vectors=n, cuts=2, extra_edges=16, partial_reply_bits=3, samples=len(pins),
                trace_sha256=sha256(raw).hexdigest())


def monitor_cases():
    capture = usb_eval.Capture(774)
    for i,rate in enumerate((1,1.015,0.985,1.015,0.985)):
        # First transaction ideal, then both drift directions at both skews.
        timing = dict(period=32/rate, phase=i/5, skew=(0,1,1,-1,-1)[i], jitter=int(i>0))
        x = bytes([0xff,0xfa,0,0x7e,0x80,i])
        capture.add(usb.token(27,i), ("IN",27,i), **timing)
        capture.add(usb.wire(x), ("DATA0",x), **timing)
        capture.add(usb.ack(), ("ACK",), **timing)
    return capture


def trial(phase, fg=True, bg=True, short=False):
    w = Wire(profile(bg))
    w.tick(n=phase)
    if short:
        c = usb_eval.Capture()
        c.add(usb.wire(b"\xfa"),("DATA0",b"\xfa"))
    else:
        c = monitor_cases()
    position = 0
    for i in range(13 if short else 192):
        cmd = (i*59+63) & 127
        position = (position + (cmd if cmd < 64 else cmd-128)) & 255
        w.send(cmd,position,4,phase=(i+phase)%4)
    length = w.t - w.boot
    check(len(c.pins)+48 < length, "monitor truncated")
    # Common trigger. Only the peer inputs vary between the control runs.
    # Use an idle J throughout boot. The host drains one byte per clock.
    for i in range(w.t):
        j = i-w.boot
        k = i*3
        if j >= 0:
            w.stream[k] = host.READ
            if not fg:
                w.stream[k+1] = w.idle
        w.stream[k+1] |= c.pins[j] if bg and 0 <= j < len(c.pins) else 1
    for ui in (0x70,0x71,0x72,0x77):
        w.tick(w.idle | 1,ui=ui)
    raw = simulate(w)
    check(list(raw[-10::3]) == [3,3 if bg else 2,3 if bg else 2,3], "fault or dropped record")
    if fg:
        judge(w,raw)
    else:
        check(not any(raw[1::3]), "passive monitor drove pins")
    records = list(usb_eval.host_records(raw[3*w.boot+2:-12:3]))
    if bg:
        check(all(g in (1,2) for _,g,_,_,_ in records), "spurious responder record")
        decoded = list(usb_monitor.decode((k,g-1,l,t,v) for k,g,l,t,v in records))
        check(decoded == c.expected, "USB data, error or timestamp mismatch")
    else:
        check(not records, "unrequested host traffic")
    return w, raw, records, len(c.expected)


def signature(w, raw):
    # Align at RUN, not the file start. The smaller foreground-only image
    # loads sooner. Include all transitions and disabled samples.
    return bytes(x for i in range(3*w.boot, len(raw)-12,3)
                 for x in (raw[i]&raw[i+1],raw[i+1]))


def together(phase):
    w, raw, rec, packets = trial(phase)
    quiet, pins, _, _ = trial(phase,bg=False)
    peer, monitor, records, _ = trial(phase,fg=False)
    trace = signature(w,raw)
    check(trace == signature(quiet,pins), "foreground changed")
    check(records == rec and raw[3*w.boot+2:-12:3] == monitor[3*peer.boot+2:-12:3],
          "monitor changed")
    return dict(phase=phase,clocks=w.t,frames=len(w.transactions),packets=packets,
                records=len(records), pins_sha256=sha256(trace).hexdigest(),
                host_sha256=sha256(raw[3*w.boot+2:-12:3]).hexdigest(),
                stimulus_sha256=sha256(w.stream).hexdigest())


def tour():
    """Hierholzer traversal. Visit every directed (position, delta) edge once."""
    unused = [128]*256
    stack, reverse = [(0,None)], []
    while stack:
        previous = stack[-1][0]
        if unused[previous]:
            unused[previous] -= 1
            cmd = unused[previous]
            delta = cmd if cmd < 64 else cmd-128
            stack.append(((previous+delta) % 256,cmd))
        else:
            reverse.append(stack.pop())
    path = reverse[::-1]
    seen = set()
    for (before,_),(after,cmd) in zip(path,path[1:]):
        check((after-before)%256 == (cmd if cmd < 64 else cmd+128), "bad reference edge")
        seen.add((before,cmd))
        yield cmd, after
    check(len(seen)==32768 and path[0]==(0,None) and path[-1][0]==0, "incomplete tour")


def exhaustive():
    w = Wire(profile(False))
    for i,(cmd,reply) in enumerate(tour()):
        w.send(cmd,reply,4,phase=i%4)
    raw = simulate(w)
    ownership(w,raw)
    for t in w.transactions:
        base = t.start-1
        # Limit storage to one frame. The chip itself runs without reloads.
        part = raw[3*base:3*(t.end+1)]
        latency = pin_judge.check(list(zip(part[::3],part[1::3])),1,
                                  [x-base for x in t.captures],t.end-base,t.expected,5,True)
        check(latency == 3 and raw[3*t.end+2]==3,"unexpected latency or status")
    return dict(frames=len(w.transactions),clocks=w.t,stimulus_sha256=sha256(w.stream).hexdigest(),
                pins_sha256=sha256(raw).hexdigest())


def controls():
    rows = []
    # Positive increments have identical semantics on the ordinary lane ADD.
    for firmware in (False,True):
        w = Wire(profile(False,firmware))
        for i in range(4):
            w.send(1,i+1,12,phase=i)
        raw = simulate(w)
        rows.append(w.judge(list(zip(raw[::3],raw[1::3])),raw[2::3]))
    check(rows == [[3]*4,[5,4,3,6]],"control lost the scheduling effect")
    return rows


def sources():
    return {str(p.relative_to(ROOT)):digest(p) for p in (
        Path(__file__),SPEC,ROOT/"v2/builder.py",ROOT/"v2/bench.py",ROOT/"v2/pin_judge.py",
        ROOT/"tests/pins.cpp",ROOT/"chip/asm.py",ROOT/"chip/host.py",
        Path(usb_eval.__file__),Path(usb_monitor.__file__),Path(usb.__file__))}


def validate(r):
    check(r["inputs"] == sources() and r["rtl"] == sha256(oe.design().encode()).hexdigest()
          == oe.read(ROOT/"evidence/joint-final.json")["route"]["variant"]["rtl_sha256"],
          "stale position demo")
    check(r["bytes"] == len(profile().image) and r["image"] == sha256(profile().image).hexdigest(),
          "wrong combined image")
    check(r["cases"]["vectors"]==13 and r["cases"]["cuts"]==2
          and r["cases"]["extra_edges"]==16 and r["cases"]["partial_reply_bits"]==3
          and r["tour"]["frames"]==32768
          and r["controls"] == [[3]*4,[5,4,3,6]], "missing controls")
    rows = r["together"]
    check([a["phase"] for a in rows] == list(range(32)) and
          len({a["stimulus_sha256"] for a in rows})==32 and
          len({a["pins_sha256"] for a in rows})==32 and
          all((a["frames"],a["packets"],a["records"]) == (192,15,125) for a in rows),
          "missing phase or concurrent work")


def run():
    WORK.mkdir(parents=True, exist_ok=True)
    binary = profile().image
    (WORK/"position-usb.bin").write_bytes(binary)
    (WORK/"position.bin").write_bytes(profile(False).image)
    r = dict(inputs=sources(), rtl=sha256(oe.design().encode()).hexdigest(),bytes=len(binary),
             image=sha256(binary).hexdigest(),cases=frozen_cases(),controls=controls(),tour=exhaustive(),
             together=[together(i) for i in range(32)])
    validate(r)
    oe.save(WORK/"report.json",r)
    return r


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true")
    args = cli.parse_args()
    r = run()
    if args.check:
        check(r == oe.read(RECORD), "position replay changed")
    print("32,768 state/request pairs. 6,144 concurrent replies, 480 USB packets, 4,000 host records.")
    print("First drive by phase. Rules", r["controls"][0], "four-lane firmware", r["controls"][1])
