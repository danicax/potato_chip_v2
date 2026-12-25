"""Standard-mode combined transaction. The target advances on actual falling edges."""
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


def results(host, values, after, limit):
    require([(k,v) for _,k,v in host] == [("word",v) for v in values], "wrong host values")
    require(all(a < t < limit for (t,_,_),a in zip(host,after)) and
            all(a[0] < b[0] for a,b in zip(host,host[1:])), "premature or unordered host data")


class Case(NamedTuple):
    name: str
    data: int
    stretch: dict
    limit: int = 36000

    @property
    def wires(self):
        return {f"p{i}": pins.OPEN_DRAIN if i < 2 else pins.PUSH_PULL for i in range(7)}

    def peer(self):
        slot, last, edge, until, out = 0, "1", -10, 0, "Z"
        for t in range(self.limit):
            if t == edge+2:
                ack = slot in (9,18,28)
                zero = 29 <= slot <= 36 and not (self.data & (1 << (36-slot)))
                out = "0" if self.data >= 0 and (ack or zero) else "Z"
            row = yield drives("0" if t < until else "Z",out)
            clk = row["p0"].level
            if (last,clk) == ("1","0"):
                slot += 1
                edge,until = t,t+self.stretch.get(slot,0)
            last = clk


def cases():
    return [Case("initial-nack",-1,{9:710}), Case("clear",0,{}),
            Case("ones",255,{9:960,18:480,19:820,28:700}),
            Case("edges",0x81,{3:950,20:600,29:840,36:745,37:560,38:920}),
            Case("alternating",0x55,{k:640 for k in range(29,37)}),
            Case("late-clock",0xa6,{1:807,9:785,22:937,31:625,34:930})]


def judge(case, trace, host):
    validate(case,trace,{"p0","p1"})
    clk,data = trace.levels("p0"),trace.levels("p1")
    sda = "".join(r["p1"].chip for r in trace.ticks)
    scl = "".join(r["p0"].chip for r in trace.ticks)
    rises = [t for t in range(1,len(clk)) if clk[t-1:t+1] == "01"]
    falls = [t for t in range(1,len(clk)) if clk[t-1:t+1] == "10"]
    n = 10 if case.data < 0 else 38
    require(clk[0] == clk[-1] == data[0] == data[-1] == "1" and
            len(rises) == len(falls) == n, "wrong SCL pulse count or idle")
    require(all(b-a >= 480 for a,b in zip(rises,rises[1:])), "clock above 100 kHz")
    require(all(b-a >= 192 for a,b in zip(rises,falls[1:])), "short high")
    changes = [t for t in range(1,len(data)) if data[t] != data[t-1]]
    require(all(clk[t] == clk[t-1] for t in changes), "simultaneous SCL and SDA edges")
    control = [t for t in changes if clk[t] == "1"]
    require([data[t] for t in control] == (["0","1"] if n==10 else ["0","0","1"]),
            "bad START, repeated START or STOP")
    start,stop = control[0],control[-1]
    require(start >= 226 and falls[0]-start >= 192, "initial START timing")
    require(stop-rises[-1] >= 192 and case.limit-stop >= 226, "STOP timing")
    if n == 38:
        restart = control[1]
        require(restart-rises[18] >= 226 and falls[19]-restart >= 192, "restart timing")
    expected = "10100100" + ("1" if n==10 else "0"+"00011011"+"0"+"1"+"10100101"+"0"+f"{case.data:08b}"+"1") + "0"
    require("".join(data[t] for t in rises) == expected, "address, register, data, ACK or NACK")
    for i,(a,b) in enumerate(zip(falls,rises),1):
        require(b-a >= max(226,case.stretch.get(i,0)), f"low or stretch at pulse {i}")
        require(scl[a] == "0" and scl[a:b].rstrip("Z").strip("0") == "",
                f"glitch while stretched at pulse {i}")
        transitions = [t for t in range(a,b+1) if sda[t] != sda[t-1]]
        require(len(transitions) <= 1 and all(1 <= t-a <= 165 and b-t >= 12 for t in transitions),
                f"data timing at pulse {i}")
        require(all(b-t >= 12 for t in changes if a <= t <= b), f"setup at pulse {i}")
        reading = i == 9 or n == 38 and (i == 18 or 28 <= i <= 37)
        end = falls[i] if i < n else stop
        if i == 19:
            end = control[1]
        want = "Z" if reading or expected[i-1] == "1" else "0"
        require(set(sda[b:end]) == {want}, f"SDA ownership at pulse {i}")
    results(host,[256 if case.data < 0 else case.data],[stop],case.limit)
