"""A single unacknowledged direct arc power forward frame."""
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
        return {f"p{i}":pins.PUSH_PULL if i else pins.OPEN_DRAIN for i in range(7)}

    def peer(self):
        fixed = dict(zip(self.wires,"Z"+f"{self.value:06b}"))
        for _ in range(self.limit):
            yield fixed


def cases():
    return [Case(f"level-{v}",v,810000) for v in [0,1,21,42,63]]


def judge(case, trace, host):
    bus = line(case,trace,host)
    start = bus.find("0")
    require(64<=start<=8000,"start deadline")
    # Quantize every transition individually. A second transition in the
    # same half bit is illegal, even when it misses the sampling point.
    grid = set()
    for i in range(start,len(bus)):
        if bus[i]!=bus[i-1]:
            pos = (i-start+10000)//20000
            require(pos<=34 and abs(i-start-pos*20000)<=1500 and pos not in grid,
                    f"unexpected transition at {i}")
            grid.add(pos)
    word = ""
    for bit in range(17):
        a,b = (bus[start+(2*bit+k)*20000+10000] for k in (0,1))
        require(a!=b,"missing Manchester edge")
        word += b
    require(word[:9]=="100001010" and int(word[9:],2)==case.value, "start, address or level")
    require(bus[start+34*20000+1500:]=="1"*(len(bus)-start-34*20000-1500), "stop")
