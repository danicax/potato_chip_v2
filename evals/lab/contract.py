"""A black-box contract at 48 MHz. All windows include both endpoints."""
from collections import defaultdict
from dataclasses import dataclass, field
from typing import NamedTuple

from evals.judges import require

HZ = 48_000_000


class Window(NamedTuple):
    first: int
    last: int
    value: object


@dataclass
class Trace:
    clocks: int
    # Each pin starts released. Record every change of drive, even if another
    # party keeps the resolved level unchanged. Host records use issue time.
    drives: dict
    records: list
    late: bool = False
    lost: bool = False
    fault: bool = False


@dataclass
class Case:
    family: str
    name: str
    profile: str
    clocks: int
    pins: tuple
    inputs: dict = field(default_factory=dict, init=False)
    outputs: dict = field(default_factory=dict, init=False)
    records: list = field(default_factory=list)

    def __post_init__(self):
        if len(set(self.pins)) != len(self.pins) or not 1 <= len(self.pins) <= 7:
            raise ValueError(self.pins)
        self.inputs = {p: [] for p in self.pins}
        self.outputs = {p: [] for p in self.pins}

    def drive(self, pin, at, level):
        seq = self.inputs[pin]
        if level not in ("0", "1", "Z") or not 0 <= at < self.clocks or seq and at < seq[-1][0]:
            raise ValueError((pin, at, level))
        if seq and at == seq[-1][0]:
            seq.pop()
        if level != (seq[-1][1] if seq else "Z"):
            seq.append((at, level))

    def expect(self, pin, first, last, level):
        seq = self.outputs[pin]
        if level == (seq[-1].value if seq else "Z"):
            return
        if not 0 <= first <= last < self.clocks or seq and first <= seq[-1].last:
            raise ValueError((pin, first, last, level))
        seq.append(Window(first, last, level))

    def report(self, first, last, kind, value):
        if not 0 <= first <= last < self.clocks:
            raise ValueError((first, last, kind, value))
        self.records.append(Window(first, last, (kind, value)))

    def stimulus(self):
        """Only this part goes to a simulation backend. No expected results."""
        return dict(clocks=self.clocks, pins=self.pins, inputs=self.inputs, hz=HZ)

    def fixture(self, latest=False):
        """Only for judge calibration. Never a simulated design result."""
        i = int(latest)
        edges = {pin: [(w[i], w.value) for w in seq] for pin, seq in self.outputs.items()}
        return Trace(self.clocks, edges, sorted((w[i], *w.value) for w in self.records))


def judge(case, trace):
    require(type(trace.clocks) is int and trace.clocks == case.clocks, "duration", case.name)
    require(set(trace.drives) == set(case.pins), "pins", case.name)
    for flag in ("late", "lost", "fault"):
        require(getattr(trace, flag) is False, flag, case.name)
    margins = []
    for pin, expected in case.outputs.items():
        actual = trace.drives[pin]
        require(len(actual) == len(expected), "drive-count", f"{pin} needs {len(expected)}, saw {len(actual)}")
        for (t, value), window in zip(actual, expected):
            require(value == window.value, "drive-value", f"{pin} at {t} expected {window.value}, saw {value}")
            require(type(t) is int and window.first <= t <= window.last, "drive-time",
                    f"{pin} at {t}, allowed {window.first}..{window.last}")
            margins.append(window.last - t)
    # Independent groups can report in either order. For each (kind, data)
    # the earliest-ending eligible window has priority, including duplicates.
    pending = defaultdict(list)
    for w in sorted(case.records, key=lambda x: x.last):
        pending[w.value].append(w)
    prev = -1
    for t, kind, value in trace.records:
        require(type(t) is int and 0 <= t < case.clocks and t >= prev, "host-order", str(t))
        prev = t
        require(type(value) is int and (kind, value) in pending, "host-value", f"{kind} {value} at {t}")
        windows = pending[kind, value]
        found = next((w for w in windows if w.first <= t <= w.last), None)
        require(found is not None, "host-time", f"{kind} {value} at {t}, allowed {windows}")
        windows.remove(found)
        margins.append(found.last - t)
    missing = [(k, v, w.first, w.last) for (k, v), queue in pending.items() for w in queue]
    require(not missing, "host-missing", str(missing))
    return min(margins, default=None)
