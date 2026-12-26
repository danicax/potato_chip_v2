"""Test only host records and sampled pins of the registered checkpoint."""
from hashlib import sha256
import sys
import types

from chip import asm
from blind.fetch_decoders import CACHE
from blind.rig import check, oe, simulate
from blind.run import capture, reject
from evals.field import srd
from v2.physical import ROOT
from v2.usb_eval import host_records
from .fetch import FILES, HERE

WORK = ROOT/"build/interop"
FIRMWARE = HERE/"firmware"


def source(name):
    return (FIRMWARE/(name+".asm")).read_text()


def image(name,pins,idle,data=()):
    init = dict(zip(pins,idle))
    return asm.image(pins,[(source(name),1,dict(enumerate(data)))],init)


def run(name,program,inputs,hz,save=False):
    """Return unmasked output, ownership and records. Keep example traces for CI."""
    out,enable,host = simulate(program,inputs)
    records = list(host_records(host))
    if save:
        WORK.mkdir(exist_ok=True,parents=True)
        (WORK/(name+".bin")).write_bytes(program)
        oe.save(WORK/(name+".json"),dict(hz=hz,cycles=len(out),external=capture(inputs),
                                         output=capture(out),enable=capture(enable),host=records))
    check(len(out)==len(inputs)==len(enable),"truncated pin capture")
    return out,enable,records


def prepare():
    if (CACHE/"decoders").is_dir():
        srd.SIGROK = CACHE
    srd.READ.update(FILES)
    # Initialize the normal sigrok shim, then install the SD module using
    # exactly the same digest check as common.srdhelper.
    srd.load("microwire")
    if "common.sdcard" not in sys.modules:
        sys.modules["common.sdcard"] = types.ModuleType("common.sdcard")
        srd._module("common.sdcard.mod",*srd._text("common/sdcard/mod.py"),"common.sdcard")
        srd._module("common.sdcard",*srd._text("common/sdcard/__init__.py"),"common.sdcard")


def decode(name,pads,hz,channels,options=None,upper=None):
    """One observation per actual chip clock. No resampling."""
    prepare()
    signals = {}
    for n in set(channels.values()):
        plane = pads.translate(bytes((v>>n)&1 for v in range(256)))
        edges = []
        pos = 0
        while (pos:=plane.find(1-(plane[0]^len(edges)%2),pos))>=0:
            edges.append(pos)
        signals[n] = plane[0],edges
    if name=="tdm_audio":
        # This upstream decoder shadows its class-level channel declarations
        # with an integer slot count. Bind the three inputs from the class.
        cls = srd.load(name)
        d = cls()
        d.options = {o["id"]:o["default"] for o in cls.options}
        d.options.update(options or {})
        d._run = types.SimpleNamespace(length=len(pads),out=[])
        d._above, d._now, d._waited = [],0,False
        srd.Run._levels(d,[signals[channels[ch["id"]]] for ch in cls.channels])
        d._before = d._levels[0]
        d.start()
        try:
            d.decode()
        except srd.End:
            pass
        return [(cls.annotations[x[0]][0],x[1][0]) for _,k,_,_,x in d._run.out if k==srd.ANN]
    stack = [(name,channels,options or {})]
    if upper:
        stack.append(upper)
    d = srd.Run(srd.Recording(signals,hz,len(pads)),stack)
    if d.error:
        raise d.error
    return d.annotations(upper[0] if upper else name)


def values(ann,label):
    return [v for k,v in ann if k==label]


def summary(program,messages,controls,**fields):
    return dict(messages=messages,image_bytes=len(program),image_sha256=sha256(program).hexdigest(),
                controls=controls,**fields)


def records_of(records):
    check(all(group==0 and lane==0 for _,group,lane,_,_ in records),"record source")
    return [(kind,*data) for kind,_,_,_,data in records]


def quiet(enable):
    check(not any(enable),"unexpected driver")


def output_only(enable,records,mask):
    check(not records and enable==bytes([mask])*len(enable),"TX ownership or unexpected record")


def bits(x,width):
    return [int(b) for b in f"{x:0{width}b}"]
