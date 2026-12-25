"""One ACKed standard data frame. Transmit-level timing is checked on every tick."""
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


def encoded(byte):
    # Independent target encoder. Divide the padded frame by the full polynomial.
    data = "0"+f"{0x123:011b}"+"0000001"+f"{byte:08b}"
    dividend = int(data,2)<<15
    while dividend.bit_length() > 15:
        dividend ^= 0xc599 << (dividend.bit_length()-16)
    sent = ""
    for bit in data+f"{dividend:015b}":
        sent += bit
        if sent.endswith(bit*5):
            sent += str(1-int(bit))
    return sent


class Case(NamedTuple):
    name: str
    value: int
    limit: int = 25000

    @property
    def wires(self):
        return {f"p{i}":pins.PUSH_PULL if i else pins.OPEN_DRAIN for i in range(7)}

    def peer(self):
        word = encoded(self.value)+"1"
        ready = drives("Z",*f"{self.value:06b}")
        ack = dict(ready,p0="0")
        first,seen,accepted = None,"",False
        for t in range(self.limit):
            row = yield ack if accepted and t-first < 96*(len(word)+1) else ready
            level = row["p0"].level
            if first is None and level=="0":
                first=t
            if first is not None and (t-first)%96==72 and len(seen)<len(word):
                seen += level
            if first is not None and t-first==96*len(word)-1:
                accepted = seen==word


def cases():
    return [Case(f"data-{v:02x}",v) for v in (0,1,2,15,16,21,32,42,62,63)]


def judge(case,trace,host):
    validate(case,trace,{"p0"})
    bus = trace.levels("p0")
    first = bus.find("0")
    require(11*96<=first<=16000,"bus-free or start deadline")
    frame,run,last,cursor = "",0,None,first
    def take():
        nonlocal cursor
        v = bus[cursor]
        require(bus[cursor:cursor+96]==v*96,"bit width")
        cursor += 96
        return v
    while len(frame)<42:
        bit = take()
        frame += bit
        run = run+1 if bit==last else 1
        last = bit
        if run==5:
            last = take()
            require(last!=bit,"missing stuff bit")
            run = 1
    require(frame[0]=="0" and int(frame[1:12],2)==0x123 and frame[12:19]=="0000001",
            "identifier, control or DLC")
    require(int(frame[19:27],2)==case.value,"payload")
    remainder = 0
    for bit in frame:
        feedback = (remainder>>14)^int(bit)
        remainder = ((remainder<<1)&0x7fff) ^ (0x4599 if feedback else 0)
    require(remainder==0,"CRC-15")
    require(all(row["p0"].chip=="Z" for row in trace.ticks[cursor:]), "controller drove trailer")
    require(take()=="1" and take()=="0", "CRC delimiter or ACK")
    require(len(bus)-cursor>=11*96 and set(bus[cursor:])=={"1"}, "EOF or intermission")
    results(host,[0],[cursor-1],case.limit)
