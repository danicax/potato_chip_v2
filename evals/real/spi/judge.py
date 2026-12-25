"""Mode 0 RDID. A reactive flash changes its output one tick after falling SCLK."""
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
    ident: bytes
    limit: int = 3000

    @property
    def wires(self):
        return dict.fromkeys(drives(), pins.PUSH_PULL)

    def peer(self):
        old, count, command, value = "Z", 0, 0, "Z"
        for _ in range(self.limit):
            row = yield drives("Z", "Z", "Z", value)
            cs, clk, mosi = (row[p].level for p in ("p0","p1","p2"))
            if cs != "0":
                count, command, value = 0, 0, "Z"
            elif old == "0" and clk == "1":
                if count < 8:
                    command = 2*command + int(mosi == "1")
                count += 1
            elif old == "1" and clk == "0" and command == 0x9f and 8 <= count < 32:
                byte, bit = divmod(count-8,8)
                value = str(self.ident[byte] >> (7-bit) & 1)
            old = clk


def cases():
    return [Case(f"id-{s}",bytes.fromhex(s)) for s in
            ("c22015","000000","ffffff","800140","010204","aa55a7","92f0e1","7fff80")]


def judge(case, trace, host):
    validate(case, trace, {"p0","p1","p2"})
    cs,clk,mosi,miso = (trace.levels(f"p{i}") for i in range(4))
    start, stop = cs.find("0"), cs.rfind("0")+1
    require(start >= 8 and stop <= case.limit-8, "selection outside capture")
    idle = cs[:start].lstrip("Z")
    require(len(idle) >= 8 and start-len(idle) <= 64 and set(idle) == {"1"} and
            set(cs[start:stop]) == {"0"} and set(cs[stop:]) == {"1"}, "bad chip select")
    low = clk[:start].lstrip("Z")
    require(len(low) >= 8 and start-len(low) <= 64 and set(low) == {"0"} and
            set(clk[stop:]) == {"0"}, "bad idle clock")
    require(set(clk[start:stop]) <= {"0","1"} and set(mosi[start:stop]) <= {"0","1"},
            "undriven clock or MOSI")
    edges = [t for t in range(start,stop+1) if clk[t] != clk[t-1]]
    require(len(edges) == 64 and clk[edges[0]] == "1" and stop-edges[-1] >= 8, "clock framing")
    require(all(8 <= b-a <= 32 for a,b in zip([start]+edges,edges)), "clock half-cycle")
    rises = edges[::2]
    require(all(mosi[t-1] == mosi[t] == mosi[t+1] for t in rises), "MOSI setup/hold")
    require("".join(mosi[t] for t in rises[:8]) == "10011111", "wrong command")
    require("".join(miso[t] for t in rises[8:]) == "".join(f"{b:08b}" for b in case.ident),
            "wrong target response on the wire")
    results(host,case.ident,[rises[15],rises[23],rises[31]],case.limit)
