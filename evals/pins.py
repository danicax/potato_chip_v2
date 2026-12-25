"""A sample is the bus just before a rising chip clock, after peer changes."""

from dataclasses import dataclass, field
from typing import Dict, List, NamedTuple, Protocol

CLOCK = 30_000_000
PUSH_PULL = "push-pull"
OPEN_DRAIN = "open-drain/pull-up"
Pins = Dict[str, str]


class Line(NamedTuple):
    chip: str
    peers: Pins
    level: str


Sample = Dict[str, Line]


def resolve(mode, chip, peers):
    """Preserve illegal highs on open drain so judges can see who drove them."""
    if mode not in (PUSH_PULL, OPEN_DRAIN):
        raise ValueError(f"unknown wire mode {mode}")
    active = {chip, *peers.values()} - {"Z"}
    if not active <= {"0", "1", "X"}:
        raise ValueError(f"invalid drive {active}")
    if not active:
        level = "1" if mode == OPEN_DRAIN else "Z"
    else:
        level = next(iter(active)) if len(active) == 1 else "X"
    return Line(chip, peers, level)


def sample(wires, chip, peers):
    for drives in (chip, *peers.values()):
        if drives.keys() != wires.keys():
            raise ValueError(f"expected pins {list(wires)}, got {list(drives)}")
    return {p: resolve(mode, chip[p], {who: pins[p] for who, pins in peers.items()})
            for p, mode in wires.items()}


@dataclass
class Trace:
    wires: Pins
    ticks: List[Sample] = field(default_factory=list)
    clock_hz: int = CLOCK

    def levels(self, pin):
        return "".join(row[pin].level for row in self.ticks)

    def export(self):
        """Lossless change list. The last event holds through clocks - 1."""
        events = []
        for t, row in enumerate(self.ticks):
            if t == 0 or row != self.ticks[t-1]:
                events.append([t, {p: line._asdict() for p, line in row.items()}])
        return dict(clock_hz=self.clock_hz, clocks=len(self.ticks), wires=self.wires, events=events)


class Backend(Protocol):
    def load(self, program: bytes) -> Pins:
        """Reset, load, launch and return current drives (0/1/Z/X)."""

    def drive(self, pins: Pins) -> None:
        """Present resolved levels at the input pads."""

    def step(self, clocks: int) -> Pins:
        """Advance with inputs held and return the new drives."""


def capture(backend: Backend, program, wires, peers, limit, *, clock_hz=CLOCK):
    """All peers see the same sample. A reaction takes effect next clock."""
    trace = Trace(wires, clock_hz=clock_hz)
    chip = backend.load(program)
    drives = {name: next(peer) for name, peer in peers.items()}
    while drives:
        if len(trace.ticks) >= limit:
            raise RuntimeError(f"peer exceeded {limit} clocks")
        row = sample(wires, chip, drives)
        trace.ticks.append(row)
        backend.drive({p: line.level for p, line in row.items()})
        chip = backend.step(1)
        for name, peer in peers.items():
            try:
                drives[name] = peer.send(row)
            except StopIteration:
                del drives[name]
        if drives and len(drives) != len(peers):
            raise RuntimeError("peers must stay connected until the end (release with Z)")
    if not trace.ticks:
        raise RuntimeError("empty capture")
    return trace
