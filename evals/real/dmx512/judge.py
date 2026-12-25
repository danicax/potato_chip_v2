"""One digital DMX512 packet, including optional full universe."""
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
    return [Case(f"slots-{n}-initial-{v:x}",(k<<4)|v,65000+2112*n)
            for k,n,v in [(0,1,0),(1,8,15),(1,8,5),(2,24,14),(3,512,10)]]


def judge(case, trace, host):
    bus = line(case,trace,host)
    mark = bus.find("1")
    start = bus.find("0")
    require(0<=mark<=128 and not bus[:mark].strip("Z") and mark+64<=start<=2000 and
            not bus[mark:start].strip("1") and "Z" not in bus[mark:], "mark or break start")
    after = bus.find("1",start)
    cursor = bus.find("0",after)
    require(4416<=after-start<=6000 and 576<=cursor-after<=1200, "break or mark after break")
    count = [1,8,24,512][case.value>>4]
    for index in range(count+1):
        block = bus[cursor:cursor+2112]
        bits = block[::192]
        require(len(bits)==11 and bits[0]=="0" and bits[-2:]=="11", f"framing slot {index}")
        require(block=="".join(bit*192 for bit in bits), f"glitch or wrong baud in slot {index}")
        expected = (17*(case.value&15)+index-1)%256 if index else 0
        require(int(bits[1:9][::-1],2)==expected, f"slot {index} value")
        cursor += 2112
    require(len(bus)-start>=57792 and not bus[cursor:].strip("1"), "extra data or missing mark")
