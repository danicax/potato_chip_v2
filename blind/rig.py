"""Only chip pins cross this boundary. Captures use the declared chip clock."""
from pathlib import Path
import subprocess

from chip import host
from evals.field import srd
from experiments import registered_oe as oe
from v2.physical import ROOT
from .fetch_decoders import CACHE, hashes

HERE = Path(__file__).resolve().parent
WORK = ROOT/"build/blind"
check = oe.require


def simulate(image, inputs):
    """Each input byte is what an outside device puts on the seven bidirectional pins."""
    idle = inputs[0]
    stream = bytearray([0,idle,2]*6)
    for data,x in host.load(image):
        stream.extend((x,idle | (int(data)<<7),3))
    start = len(stream)
    active = bytearray([host.READ,0,3])*len(inputs)
    active[1::3] = inputs
    stream.extend(active)
    for i in range(3):
        stream.extend((0x70+i,inputs[-1],3))
    raw = subprocess.check_output([oe.rtl_exe()],input=stream,timeout=180)
    check(len(raw)==len(stream),"truncated simulation")
    check(not any(raw[1:start:3]),"pin driven during boot")
    status = list(raw[-7::3])
    check(all(s in (2,3) for s in status),f"fault or record loss {status}")
    return raw[start:-9:3],raw[start+1:-9:3],raw[start+2:-9:3]


def decode(name,pads,rate,channels,options=None):
    srd.READ.update(hashes())
    if (CACHE/"decoders").is_dir():
        srd.SIGROK = CACHE
    signals = {}
    for n in set(channels.values()):
        levels = pads.translate(bytes((v>>n)&1 for v in range(256)))
        changes = []
        start = 0
        while True:
            start = levels.find(1-(levels[0]^len(changes)%2),start)
            if start<0:
                break
            changes.append(start)
        signals[n] = (levels[0],changes)
    decoder = srd.Run(srd.Recording(signals,rate,len(pads)),[(name,channels,options or {})])
    if decoder.error:
        raise decoder.error
    ann = srd.load(name).annotations
    return [(ann[data[0]][0],data[1][0]) for _,kind,_,_,data in decoder.out if kind==srd.ANN]
