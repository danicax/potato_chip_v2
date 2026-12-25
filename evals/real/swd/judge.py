"""ID-only SWD fixture. The target releases the physical wire outside its reply."""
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
    damage: int
    limit: int = 6000

    @property
    def wires(self):
        return dict.fromkeys(drives(),pins.PUSH_PULL)

    def peer(self):
        # The target updates a tick after each rising edge of the incoming clock.
        payload = f"{self.data:032b}"[::-1]
        reply = "100"+payload+str(payload.count("1")%2 ^ self.damage)
        old,count,request,value = "Z",0,"","Z"
        for _ in range(self.limit):
            row = yield drives("Z",value)
            clk = row["p0"].level
            if (old,clk)==("0","1"):
                count += 1
                if count<=8:
                    request += row["p1"].level
                if request=="10100101" and 9<=count<45:
                    value = reply[count-9]
                else:
                    value = "Z"
            old = clk


def cases():
    return [Case(f"id-{v:08x}-bad-{flip}",v,flip) for v,flip in [
        (0x2ba01477,0),(0x01234567,0),(0x80010001,0),(0,0),(0xffffffff,0),
        (0x2ba01477,1),(0x40000000,1)]]


def judge(case, trace, host):
    validate(case,trace,{"p0","p1"})
    clk,wire = trace.levels("p0"),trace.levels("p1")
    data = "".join(r["p1"].chip for r in trace.ticks)
    first = clk.find("0")
    require(0<=first<=64 and not clk[:first].strip("Z") and not set(clk[first:])-set("01"), "clock idle")
    edges = [t for t in range(first+1,len(clk)) if clk[t]!=clk[t-1]]
    require(len(edges)==108 and edges[0]<=200 and edges[0]-first>=12 and len(clk)-edges[-1]>=12,
            "expected 54 complete clock pulses")
    require(all(12<=b-a<=48 for a,b in zip(edges,edges[1:])), "clock width")
    rise,fall = edges[::2],edges[1::2]
    for i,bit in enumerate("10100101"):
        require(set(data[rise[i]-2:fall[i]])=={bit}, f"request bit {i}")
    require(set(data[fall[7]:rise[8]-2]) <= {"1","Z"} and
            set(data[rise[8]-2:fall[45]])=={"Z"}, "turnaround or contention")
    require(not data[fall[7]:fall[45]].rstrip("Z").strip("1"), "reasserted driver during turnaround")
    require(not data[fall[45]:].lstrip("Z").strip("0") and set(data[rise[46]-2:])=={"0"},
            "missing eight low idle clocks")
    bits = "".join(wire[i] for i in rise[9:45])
    require(bits[:3]=="100" and set(bits)<=set("01"), "ACK or missing read")
    value = int(bits[3:-1][::-1],2)
    error = bits[3:].count("1")%2
    require(value==case.data and error==case.damage, "wrong target response")
    results(host,[value&65535,value>>16,error],[rise[44]]*3,case.limit)
