"""A finite pin stimulus and its externally observable obligations."""

from dataclasses import dataclass, field
from typing import List, NamedTuple, Tuple

from evals.judges import require
from evals.pins import Pins

CLOCK = 60_000_000
WARMUP = 256  # keep firmware setup time independent of the signal-speed sweep


class Event(NamedTuple):
    clock: int                   # deciding pad sample (exclusive lower bound)
    kind: str
    value: int
    budget: int                  # inclusive upper bound, in clocks


class Change(NamedTuple):
    clock: int                   # SCL fall or watchdog expiry
    drive: str
    rule: str


@dataclass
class Case:
    job: str
    name: str
    clocks_per_bit: int
    wires: Pins
    runs: List[Tuple[int, str]] = field(default_factory=list)  # exclusive end, peer drives
    events: List[Event] = field(default_factory=list)
    changes: List[Change] = field(default_factory=list)

    @property
    def limit(self):
        return self.runs[-1][0] if self.runs else 0

    def hold(self, drives, clocks):
        assert clocks > 0 and len(drives) == len(self.wires)
        end = self.limit + clocks
        if self.runs and drives == self.runs[-1][1]:
            self.runs.pop()
        self.runs.append((end, drives))

    def peer(self):
        start = 0
        for end, levels in self.runs:
            pins = dict(zip(self.wires, levels))
            for _ in range(start, end):
                yield pins
            start = end


def check_host(case, host):
    """Compare the ordered log, including silence before and after each response."""
    worst = 0
    previous = -1
    for i, (at, kind, value, budget) in enumerate(case.events):
        label = f"{case.job}-{kind}"
        require(i < len(host), label, f"missing record {i} after {at}")
        record = host[i]
        require(isinstance(record, (tuple, list)) and len(record) == 3,
                "host-record", f"record {i}: {record!r}")
        t, got, data = record
        require(type(t) is int and previous <= t < case.limit,
                "host-clock", f"record {i} at {t!r}")
        if case.job == "usb" and got == "eop" and kind != "eop":
            end = next(e.clock for e in case.events[i:] if e.kind == "eop")
            require(t > end, "usb-eop-early", f"at {t}, return to J at {end}")
        require(got == kind, label, f"record {i}: expected {kind}, saw {got!r}")
        require(t > at, label + "-early", f"at {t}, decision {at}")
        require(t <= at + budget, label + "-late", f"at {t}, deadline {at+budget}")
        require(type(data) is int, "host-value", f"record {i}: {data!r}")
        if kind == "mask":
            require(data >= 0 and not data & ~value, "uart-extra", f"{data:#x} vs {value:#x}")
            require(data == value, "uart-missing", f"{data:#x} vs {value:#x}")
        else:
            require(data == value, label, f"record {i}: expected {value}, saw {data}")
        previous = t
        worst = max(worst, t - at)
    require(len(host) == len(case.events), "host-extra", f"expected {len(case.events)} records")
    return worst


def check_pins(case, trace):
    """Verify even hidden drivers. Only the I2C target can ever enable an output."""
    require(trace.clock_hz == CLOCK, "capture-clock", f"expected {CLOCK} Hz, got {trace.clock_hz}")
    require(trace.wires == case.wires and len(trace.ticks) == case.limit,
            "capture", f"expected {case.wires}, {case.limit} clocks")
    bus = case.job == "i2c"
    changes = []
    previous = "Z"
    start = 0
    for end, levels in case.runs:
        for pin, drive in zip(case.wires, levels):
            peer = {"peer": drive}
            expected = "1" if drive == "Z" else drive
            for t in range(start, end):
                line = trace.ticks[t].get(pin)
                if line is None or line.peers != peer:
                    require(False, "stimulus", f"{pin} at {t}")
                chip = line.chip
                if chip != "Z":
                    require(bus, case.job + "-passive", f"driving {pin} at {t}")
                    require(chip == "0", "i2c-open-drain", f"{pin} at {t}")
                    require(pin == "sda", "i2c-stretch", f"SCL held at {t}")
                if bus and pin == "sda" and chip != previous:
                    changes.append((t, chip))
                    previous = chip
                if line.level != ("0" if chip == "0" else expected):
                    require(False, "resolution", f"{pin} at {t}")
        start = end
    return changes
