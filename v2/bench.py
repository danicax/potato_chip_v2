"""External wire stimuli for production V2, with a fixed profile per run."""
from argparse import ArgumentParser
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import random
from arch.latency import firmware
from . import pin_judge
from .builder import VARIANTS, Frame, example
from .sim import RTL, ROOT, simulate


@dataclass(frozen=True)
class Transaction:
    start: int
    captures: list
    end: int
    value: int
    expected: int


class Wire:
    def __init__(self, program):
        self.f = f = program.frame
        self.program = program
        self.idle = (int(not f.select_high) << f.pins[2]) | (int(f.falling) << f.pins[1])
        self.stream = bytearray()
        self.transactions = []
        self.load(program.image)

    @property
    def t(self):
        return len(self.stream)//3

    def tick(self, pads=None, n=1, ui=0x77, data=0, ctl=3):
        self.stream.extend(bytes((ui,(self.idle if pads is None else pads) | data << 7,ctl))*n)

    def load(self, image):
        self.tick(n=4,ui=0,ctl=2)
        self.tick(ui=0)
        self.tick(ui=0x10)
        for b in image:
            self.tick(ui=b,data=1)
        self.tick(ui=2)
        self.boot = self.t
        self.tick(n=16)

    def state(self, clk, bit):
        f = self.f
        return (int(f.select_high) << f.pins[2] |
                (clk ^ int(f.falling)) << f.pins[1] | bit << f.pins[0])

    def send(self, value, expected, gap, phase=0, period=8):
        f = self.f
        if not 0 <= value < 1<<f.rx_bits or period%2 or gap<4:
            raise ValueError("invalid frame")
        half = period//2
        delay = (phase - (self.t - self.boot + period*f.rx_bits-half)) % self.program.lanes
        self.tick(n=delay)
        for k in range(f.rx_bits):
            b = (value >> (k if f.lsb else f.rx_bits-1-k)) & 1
            self.tick(self.state(0,b),half)
            if k!=f.rx_bits-1:
                self.tick(self.state(1,b),half)
        start = self.t
        high = min(gap//2,half)
        self.tick(self.state(1,b),high)
        self.tick(self.state(0,b),gap-high)
        captures = []
        for j in range(f.tx_bits):
            captures.append(self.t)
            self.tick(self.state(1,0),half)
            self.tick(self.state(0,0),half)
        self.tick(n=12)
        self.transactions.append(Transaction(start,captures,self.t-1,value,expected))

    def run(self, groups=3):
        output = simulate(self.stream, VARIANTS.index(self.program.variant), groups)
        pins = list(zip(output[::3],output[1::3]))
        return pins, output[2::3]

    def judge(self, pins, status):
        f = self.f
        latencies = []
        if status[self.boot+15]!=3:
            raise ValueError(f"not ready after boot, status {status[self.boot+15]:02x}")
        for i, tr in enumerate(self.transactions):
            try:
                lat = pin_judge.check(pins,tr.start,tr.captures,tr.end,tr.expected,
                                      f.pins[3],f.lsb,f.open_drain)
                if status[tr.end]!=3:
                    raise ValueError(f"unexpected status {status[tr.end]:02x}")
                if lat is not None and not 3 <= lat <= self.program.worst_clocks:
                    raise ValueError(f"latency {lat} violates the profile")
            except ValueError as err:
                raise ValueError(f"frame {i}, value {tr.value}, start {tr.start}: {err}") from err
            if lat is not None:
                latencies.append(lat)
        return latencies


def measure(variant, job, lanes=4, full=False, groups=3):
    program = example(job,variant,lanes)
    w = Wire(program)
    values = [(149*i+53+phase*41)%256 for phase in range(lanes)
              for i in range(256 if full else 8)]
    replies = ([(x^165) if x<128 else ((x&15)*73+41)&255 for x in values] if job=="mixed"
               else firmware.expected(job, values))
    rng = random.Random(89)
    for i,(value,expected) in enumerate(zip(values,replies)):
        phase = i//(256 if full else 8)
        gap = program.earliest_capture
        if not full or job=="mixed":
            gap += rng.choice((0,0,1,4,8,16))
        w.send(value,expected,gap,phase)
    pins,status = w.run(groups)
    delays = w.judge(pins,status)
    if len(delays) != len(values):
        raise ValueError("missing observed reply")
    return dict(job=job,groups=groups,**program.report(),frames=len(values),
                clocks=w.t,worst_observed=max(delays),best_observed=min(delays),
                min_gap=min(t.captures[0]-t.start for t in w.transactions),
                max_gap=max(t.captures[0]-t.start for t in w.transactions))


def run(full):
    n = pin_judge.selftest()
    if n != 12:
        raise ValueError("failed judge calibration")
    rows = []
    for v in VARIANTS:
        for job in (*firmware.NAMES,"mixed"):
            if v=="fused" and job=="mixed":
                continue
            for k in (1,2,4):
                row = measure(v,job,k,full and k==4)
                rows.append(row)
                print(v,job,k,row["frames"],row["worst_observed"],flush=True)
    return dict(level="integrated RTL, digital samples before rising edge",hz=48000000,
                rtl={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in RTL},
                judge_controls=n,full=full,rows=rows,frames=sum(r["frames"] for r in rows))


if __name__=="__main__":
    ap=ArgumentParser()
    ap.add_argument("--full",action="store_true")
    ap.add_argument("--output",type=Path)
    a=ap.parse_args()
    report=run(a.full)
    if a.output:
        a.output.parent.mkdir(exist_ok=True,parents=True)
        a.output.write_text(json.dumps(report,indent=2)+"\n")
    print(report["frames"],"frames passed")
