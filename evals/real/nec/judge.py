"""Full NEC message or repeat with measured carrier, not just an envelope."""
import re
from typing import NamedTuple

from evals import pins


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def line(case, trace, host):
    require(trace.clock_hz == 48_000_000 and trace.wires == case.wires, "wrong fixture")
    require(len(trace.ticks) == case.limit and not host, "recording or host traffic")
    # Repeated, immutable pin samples may be interned by the long-frame runner.
    previous = None
    for t, row in enumerate(trace.ticks):
        if row is previous:
            continue
        previous = row
        require(row.keys() == trace.wires.keys(), "pin count")
        for pin, sig in row.items():
            if sig.level == "X" or sig.chip not in ("0","1","Z"):
                raise AssertionError(f"bad level on {pin} at {t}")
            if pin != "p0" and sig.chip != "Z":
                raise AssertionError(f"chip drove input at {t}")
            if trace.wires[pin] == pins.OPEN_DRAIN and sig.chip == "1":
                raise AssertionError(f"chip drove active high at {t}")
    return trace.levels("p0")


class Case(NamedTuple):
    name: str
    value: int
    limit: int

    @property
    def wires(self):
        return {f"p{i}":pins.PUSH_PULL for i in range(7)}

    def peer(self):
        fixed = dict(zip(self.wires,"Z"+f"{self.value:06b}"))
        for _ in range(self.limit):
            yield fixed


def cases():
    return [Case(f"frame-{v:02x}",v,3500000) for v in [0,21]] + [
        Case(f"repeat-{v:02x}",32+v,600000) for v in [0,12,31]]


def judge(case, trace, host):
    bus = line(case,trace,host)
    begin = bus.find("0")
    require(0<=begin<=128 and not bus[:begin].strip("Z") and "Z" not in bus[begin:], "idle")
    bursts = []
    for pulse in re.finditer("1+",bus):
        t = pulse.start()
        require(300<=pulse.end()-t<=445, f"carrier width at {t}")
        if not bursts or t-bursts[-1][-1]>3000:
            bursts.append([t])
        else:
            require(1230<=t-bursts[-1][-1]<=1295, f"carrier period at {t}")
            bursts[-1].append(t)
    repeat = bool(case.value & 32)
    require(len(bursts)==(2 if repeat else 34), "burst count")
    require(begin+12<=bursts[0][0]<=4000 and len(bus)-bursts[-1][-1]-1260>=5000, "start or end")
    def near(value, nominal, percent):
        return 100*abs(value-nominal)<=nominal*percent
    for k,pulses in enumerate(bursts):
        length = pulses[-1]+1260-pulses[0]
        require(near(length,27000,6) if k else near(length,432000,2), f"burst {k} length")
    require(near(bursts[1][0]-bursts[0][0],540000 if repeat else 648000,2), "leader space")
    if repeat:
        return
    payload = [0]*4
    for i,(a,b) in enumerate(zip(bursts[1:],bursts[2:])):
        period = b[0]-a[0]
        bit = int(period>81000)
        require(near(period,54000<<bit,5),f"bit time {i}")
        payload[i//8] |= bit << (i%8)
    addr,inv,cmd,check = payload
    require(addr==0x34 and cmd==case.value and addr^inv==cmd^check==255, "decoded bytes")
