"""WS2812B original profile. Decode pulse widths from the captured output."""
from itertools import groupby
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
    rgb: int
    limit: int = 9000

    @property
    def wires(self):
        return dict.fromkeys(drives(), pins.PUSH_PULL)

    def peer(self):
        levels = drives("Z", *f"{self.rgb:06b}")
        for _ in range(self.limit):
            yield levels


def cases():
    return [Case(f"rgb-{rgb:02x}",rgb) for rgb in (0, 63, 48, 12, 3, 6, 27, 57, 38)]


def judge(case, trace, host):
    validate(case, trace, {"p0"})
    require(not host, "unexpected host traffic")
    runs = [(k,len(list(g))) for k,g in groupby(row["p0"].chip for row in trace.ticks)]
    if runs and runs[0][0] == "Z":
        require(runs.pop(0)[1] <= 128, "no startup drive")
    require(len(runs) == 49 and runs[0][0] == "0" and runs[0][1] > 2400, "reset or bit count")
    data = 0
    for i in range(24):
        (a,high),(b,low) = runs[1+2*i:3+2*i]
        require((a,b) == ("1","0"), f"drive lost at bit {i}")
        if 12 <= high <= 26:
            bit, bounds = 0, (34,48)
        elif 32 <= high <= 45:
            bit, bounds = 1, (15,28)
        else:
            raise AssertionError(f"high time at bit {i} was {high}")
        if i == 23:
            require(low > 2400, "missing terminal reset")
        else:
            require(bounds[0] <= low <= bounds[1] and 32 <= high+low <= 88,
                    f"low or total time at bit {i}")
        data = 2*data+bit
    red,green,blue = (85*((case.rgb >> s) & 3) for s in (4,2,0))
    require(data == (green<<16 | red<<8 | blue), "wrong pixel or byte order")
