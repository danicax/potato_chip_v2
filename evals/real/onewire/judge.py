"""DS2401, standard speed, one device. Slot boundaries are determined by the host."""
import re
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


def crc(data):
    # Polynomial division in normal bit order. ROM bytes travel LSB first.
    remainder = 0
    for byte in data:
        for i in range(8):
            feedback = (remainder >> 7) ^ (byte >> i & 1)
            remainder = (remainder << 1) & 255
            if feedback:
                remainder ^= 0x31
    return int(f"{remainder:08b}"[::-1],2)


class Case(NamedTuple):
    name: str
    rom: bytes
    delay: int
    width: int
    zero: int
    limit: int = 360000

    @property
    def wires(self):
        return {f"p{i}": pins.PUSH_PULL if i else pins.OPEN_DRAIN for i in range(7)}

    def peer(self):
        # Never infer master release from a wire the target is holding low.
        old, slot, begin, end = "1", -1, 0, 0
        free, sink = drives(),drives("0")
        for t in range(self.limit):
            row = yield sink if begin <= t < end else free
            level = row["p0"].level
            if (old,level) == ("1","0") and not begin <= t < end:
                slot += 1
                if self.rom and 9 <= slot <= 72:
                    byte,k = divmod(slot-9,8)
                    if not self.rom[byte] & (1<<k):
                        begin,end = t+48,t+self.zero
            if slot == 0 and (old,level) == ("0","1") and self.rom and end == 0:
                begin,end = t+self.delay,t+self.delay+self.width
            old = level


def cases():
    out = [Case("absent",b"",0,0,0)]
    for name,serial,delay,width,zero,flip in [
        ("early","000000000000",720,2880,721,0),
        ("late","ffffffffffff",2880,11520,2160,0),
        ("mixed","a55a018003c7",1550,5120,1333,0),
        ("crc-bit","102030405060",1884,7400,1777,0x40)]:
        body = bytes.fromhex("01"+serial)
        out.append(Case(name,body+bytes([crc(body)^flip]),delay,width,zero))
    return out


def judge(case, trace, host):
    validate(case,trace,{"p0"})
    drive = "".join(row["p0"].chip for row in trace.ticks)
    pulses = [m.span() for m in re.finditer("0+",drive)]
    require(len(pulses) == (73 if case.rom else 1), "missing or extra controller pulse")
    (start,up),slots = pulses[0],pulses[1:]
    require(48 <= start <= 2000 and 23040 <= up-start <= 46080, "bad reset")
    level = trace.levels("p0")
    response = level[up:up+23040]
    require(response == ("1"*case.delay+"0"*case.width).ljust(23040,"1"), "presence")
    if not case.rom:
        results(host,[2],[up+23040-1],case.limit)
        return
    require(slots[0][0]-up >= 23040, "reset recovery")
    for i,(a,b) in enumerate(slots):
        following = slots[i+1][0] if i+1 < len(slots) else case.limit
        require(following-a >= 2880 and (i==71 or following-a <= 5760), f"slot {i} period")
        require(b <= following-48 and level[following-48:following] == "1"*48, f"slot {i} recovery")
        if i < 8:
            low,high = (48,720) if (0x33 >> i) & 1 else (2880,5760)
            require(low <= b-a <= high, f"command bit {i}")
        else:
            require(48 <= b-a <= 480, f"read initiation {i}")
            j,k = divmod(i-8,8)
            require(level[a+670] == str(case.rom[j]>>k & 1), f"wire bit {i}")
    # A single input error has a nonzero residue over all 64 bits.
    words = list(case.rom) + [int(crc(case.rom) != 0)]
    after = [slots[15+i*8][0]+670 for i in range(8)]
    results(host,words,after+[after[-1]],case.limit)
