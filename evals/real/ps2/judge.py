"""PS/2 device-to-host byte, with the receiver inhibiting the beginning."""
from typing import NamedTuple

from evals import pins


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def drives(*values):
    return {f"p{i}": values[i] if i < len(values) else "Z" for i in range(7)}


def validate(case, trace, outputs):
    require(trace.clock_hz == 48_000_000 and trace.wires == case.wires, "wrong fixture")
    require(len(trace.ticks) == case.limit, "short or extended recording")
    for t, row in enumerate(trace.ticks):
        if row.keys() != case.wires.keys():
            raise AssertionError(f"pin count at {t}")
        for pin, line in row.items():
            if line.chip not in ("0","1","Z") or line.level == "X":
                raise AssertionError(f"bad level on {pin} at {t}")
            if pin not in outputs and line.chip != "Z":
                raise AssertionError(f"chip drove {pin} at {t}")
            if case.wires[pin] == pins.OPEN_DRAIN and line.chip == "1":
                raise AssertionError(f"active high on {pin} at {t}")


class Case(NamedTuple):
    name: str
    inhibit: int
    select: int
    limit: int = 65500

    @property
    def wires(self):
        return {f"p{i}":pins.OPEN_DRAIN if i<2 else pins.PUSH_PULL for i in range(7)}

    def peer(self):
        hold = drives("0","Z",str(self.select))
        free = drives("Z","Z",str(self.select))
        for t in range(self.limit):
            yield hold if t < self.inhibit else free


def cases():
    return [Case(f"key-{select}-wait-{delay}",delay,select)
            for delay,select in [(0,0),(0,1),(1,1),(2399,0),(2401,1),(5791,0),(8500,1)]]


def judge(case, trace, host):
    validate(case,trace,{"p0","p1"})
    require(not host, "unexpected host records")
    clk,dat = trace.levels("p0"),trace.levels("p1")
    require(all(row["p0"].chip == row["p1"].chip == "Z"
                for row in trace.ticks[:case.inhibit+2400]), "inhibit or bus-free violation")
    falling = [i for i in range(1,len(clk)) if clk[i-1:i+1]=="10"]
    rising = [i for i in range(case.inhibit+1,len(clk)) if clk[i-1:i+1]=="01"]
    require(len(rising)==len(falling)==11 and clk[-1]==dat[-1]=="1", "clock framing")
    require(all(1440<=b-a<=2400 for a,b in zip(falling,rising)), "low duration")
    require(all(1440<=b-a<=2400 for a,b in zip(rising,falling[1:])), "high duration")
    changes = [i for i in range(1,len(dat)) if dat[i]!=dat[i-1]]
    require(changes and 2400<=changes[0]-case.inhibit<=6000, "start deadline")
    word = "".join(dat[t] for t in falling)
    require(word[0]=="0" and word[-1]=="1" and word[1:10].count("1")%2==1, "start, stop or parity")
    require(int(word[1:9][::-1],2) == (0x32 if case.select else 0x1c), "wrong scan code")
    seen = set()
    for t in changes:
        index = next((j for j,f in enumerate(falling) if f>t),None)
        require(index is not None and index not in seen, "extra data edge")
        seen.add(index)
        previous = rising[index-1] if index else case.inhibit
        require(t-previous>=240 and 240<=falling[index]-t<=1200, "data changed outside window")
