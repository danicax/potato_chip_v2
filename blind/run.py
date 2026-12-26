"""Replay all six draws, report every outcome and return failure for any regression."""
import argparse
from dataclasses import replace
from hashlib import sha256
import json
from .cases import cases
from .draw import draw
from .judge import changes, crc, meaning, observe, response, TIMING
from .rig import HERE, WORK, check, oe, simulate
from v2.certify import RTL


def reject(call,reason=None):
    try:
        call()
    except ValueError as err:
        if reason is not None and str(err)!=reason:
            raise
        return str(err)
    raise ValueError("negative control escaped")


def capture(samples):
    return [[i,x] for i,x in enumerate(samples) if not i or samples[i-1]!=x]


def score(c,other,stem):
    image = c.image()
    (WORK/(stem+".bin")).write_bytes(image)
    out,enable,records = simulate(image,c.inputs)
    trace = dict(chip_hz=c.rate,cycles=len(out),external=capture(c.inputs),
                 out=capture(out),oe=capture(enable),host=capture(records))
    oe.save(WORK/(stem+".json"),trace)
    bus = response(c,out,enable,records)
    TIMING[c.name](c,bus)
    ann = observe(c,bus)
    decoded = meaning(c,ann)
    wrong = reject(lambda: meaning(other,ann))
    # Delay the first reference pulse by one clock. The sensor's first two
    # edges belong to the peer. For the display, move SCLK rather than CS.
    shift = changes(bus,1 if c.name=="st7735" else 0)[2 if c.name=="am230x" else 0]
    bad = bytearray(bus)
    bad[shift] = bad[shift-1]
    timing = reject(lambda: TIMING[c.name](c,bad))
    damaged = bytearray(enable)
    damaged[shift] ^= 0x40
    owner = reject(lambda: response(c,out,bytes(damaged),records))
    controls = dict(wrong_message=wrong,shifted_edge=timing,extra_driver=owner)
    if c.name=="sae_j1850_vpw":
        # The upstream decoder will still give a complete frame. Change only
        # the CRC's final bit by shortening/lengthening a *legal* pulse.
        a,b = changes(bus)[-2:]
        bad = bytearray(bus)
        bad[a:a+128] = bytes([1])*(192-(b-a))+bytes((b-a)-64)
        bad_ann = observe(c,bad)
        controls["legal_pulse_wrong_crc"] = reject(lambda: meaning(c,bad_ann),"VPW CRC")
    return dict(input=c.payload.hex(),decoded=decoded,cycles=len(bus),controls=controls,
                image_sha256=sha256(image).hexdigest(),
                trace_sha256=sha256((WORK/(stem+".json")).read_bytes()).hexdigest())


def reactive(sensor):
    # Same sensor image throughout. Force a timer wrap in both sides of the request.
    image = sensor.image()
    for start,width,tail in ((100,0,6500),(100,999,6500),(100,6500,0)):
        levels = bytes([1])*start+bytes(width)+bytes([1])*tail
        _,enable,host = simulate(image,levels)
        check(not any(enable) and not any(host),"answered idle, short or stuck-low request")
    tests = [(101,1000),(172,1001),(333,1257),(65000,1789),(65540,2000)]
    for start,width in tests:
        c = replace(sensor,inputs=bytes([1])*start+bytes(width)+bytes([1])*5600)
        bus = response(c,*simulate(image,c.inputs))
        TIMING[c.name](c,bus)
        meaning(c,observe(c,bus))
    return dict(status="pass",reply_delay_us=30,requests=tests,
                silent=["idle","999 us","held low throughout"])


def run():
    WORK.mkdir(parents=True,exist_ok=True)
    check(sha256(oe.design().encode()).hexdigest()==RTL,"functional RTL changed")
    check(crc(b"123456789")==0x4b,"CRC reference")
    chosen = draw(oe.read(HERE/"beacon.json"))
    check(chosen==oe.read(HERE/"draw.json"),"draw changed")
    results = []
    sensor = None
    for task in chosen["tasks"]:
        name = task["decoder"]
        result = dict(decoder=name,status="failed",messages=[])
        results.append(result)
        try:
            group = list(cases(task))
            check(len(group)>=2 and len({x.fields for x in group})==len(group),"payload diversity")
            check(b"".join(c.payload for c in group).hex()==task["payload"],"incomplete draw")
            first = group[0]
            check(0<first.rate<=48_000_000,"chip rate")
            if name=="am230x":
                sensor = first
            # asm.image emits a full data section before the executable section.
            code = first.image()[6+3+512:]
            check(code[:2]==bytes(2) and len(code)==3+4*code[2],"program section")
            result.update(chip_hz=first.rate,image_bytes=len(first.image()),words_including_halt=code[2],
                          executable_sha256=sha256(code).hexdigest())
            for i,c in enumerate(group):
                check(c.rate==first.rate and c.image()[521:]==code,"changed program or clock")
                result["messages"].append(score(c,group[(i+1)%len(group)],f"{name}-{i}"))
            result["status"] = "pass"
            result["warnings"] = []
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        print(name,result["status"],len(result["messages"]),result.get("error",""))
    try:
        extra = reactive(sensor)
    except Exception as exc:
        extra = dict(status="failed",error=f"{type(exc).__name__}: {exc}")
    print("reactive",extra)
    return dict(round=chosen["round"],rtl_sha256=RTL,tasks=results,reactive=extra)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true")
    args = parser.parse_args()
    result = run()
    report = WORK/"results.json"
    oe.save(report,result)
    check(all(t["status"]=="pass" for t in [*result["tasks"],result["reactive"]]),
          "incomplete trial, see "+str(report))
    if args.check:
        check(report.read_bytes()==(HERE/"results.json").read_bytes(),"result drift")


if __name__=="__main__":
    main()
