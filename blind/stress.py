"""Supplementary sweep. Keep the six public scores separate from generated cases."""
from dataclasses import replace
from hashlib import sha256
import random
from .cases import cases
from .draw import draw, HERE
from .judge import TIMING, meaning, observe, response
from .rig import WORK, check, oe, simulate
from v2.certify import RTL


def sweep():
    WORK.mkdir(parents=True,exist_ok=True)
    check(sha256(oe.design().encode()).hexdigest()==RTL,"functional RTL changed")
    chosen = draw(oe.read(HERE/"beacon.json"))
    rng = random.Random(chosen["round"])
    reference = oe.read(HERE/"results.json")["tasks"]
    report = {}
    for task,ref in zip(chosen["tasks"],reference):
        name = task["decoder"]
        check(name==ref["decoder"],"task order")
        outputs = sha256()
        for i in range(256):
            # All first-byte values. Cover explicit sign and carry
            # boundaries, with a random suffix everywhere else.
            payload = (bytes([i])*8 if i in (0,1,127,128,254,255) else
                       bytes([i]+[rng.randrange(256) for _ in range(7)]))
            c = next(cases(dict(task,payload=payload.hex())))
            unused = 127 ^ ((1<<len(c.pins))-1)
            varying = rng.randbytes(len(c.inputs))
            levels = bytes(x | (y&unused) for x,y in zip(c.inputs,varying))
            c = replace(c,inputs=levels)
            image = c.image()
            check(sha256(image[521:]).hexdigest()==ref["executable_sha256"],"program changed")
            try:
                bus = response(c,*simulate(image,levels))
                TIMING[name](c,bus)
                decoded = meaning(c,observe(c,bus))
            except Exception as err:
                raise ValueError(f"{name} input {payload.hex()} failed") from err
            outputs.update(decoded.encode()+b"\n")
        report[name] = dict(messages=256,decoded_sha256=outputs.hexdigest())
        print(name,"256 additional messages with noisy unused inputs passed",flush=True)
    check(len(report)==6,"missing protocol")
    oe.save(WORK/"stress.json",dict(seed=chosen["round"],tasks=report))
    check(oe.read(WORK/"stress.json")==oe.read(HERE/"stress.json"),"stress result drift")


if __name__=="__main__":
    sweep()
