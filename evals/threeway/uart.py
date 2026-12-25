"""Pass the original mystery UART alphabet and edge lists to its codebook judge."""

from evals.mystery_uart import oracle, vectors
from evals.pins import PUSH_PULL
from .common import CLOCK, WARMUP, Case, Event

WIRES = dict(rx=PUSH_PULL, end=PUSH_PULL)


def rates(cpb):
    # 521 denotes the real 60 MHz / 115200 profile, including fractional bits.
    if cpb == 521:
        return vectors.BAUDS
    return tuple(round(CLOCK / (cpb * (115200 // baud))) for baud in vectors.BAUDS)


def stimulus(name, cpb, wire):
    case = Case("uart", name, cpb, WIRES)
    end = wire["end_cycle"]
    level = 1
    for t, bit in wire["edges"][1:]:
        case.hold(str(level) + "0", t - case.limit)
        level = bit
    if end > case.limit:
        case.hold(str(level) + "0", end - case.limit)
    budget = 2 * cpb
    case.hold(str(level) + "1", 1 + budget)
    answer = oracle.oracle(wire)["masks"][-1][1]
    case.events.append(Event(end, "mask", answer, budget))
    return case


def cases(cpb, rng, count):
    bauds = rates(cpb)
    fast = bauds[-1]

    def emit(name, rate, fmt, data, gaps):
        wire = vectors.wire(rate, fmt, data, gaps, WARMUP + rng.randrange(cpb), bauds)
        return stimulus(name, cpb, wire)

    yield emit("ambiguous", fast, "8N1", [0x41], [1])
    yield emit("unique", bauds[0], "8E1", [0], [0])
    for gap in (0, 1):
        yield emit(f"rearm-{gap}", fast, "8N1", [0x41, 0x43], [gap, 1])
    yield emit("long", fast, "7E1", [65] * 12, [0] * 12)

    def raw(name, end, edges):
        return stimulus(name, cpb, dict(clock_hz=CLOCK, end_cycle=end,
                                       edges=[[0, 1]] + edges, hyps=vectors.hypotheses(bauds)))

    start = WARMUP + 16 + rng.randrange(cpb)
    center = start + (CLOCK + fast) // (2 * fast)
    yield raw("idle", center, [])
    yield raw("incomplete", center - 1, [[start, 0]])
    yield raw("tie", center, [[start, 0], [center, 1]])
    yield raw("none", start + 12 * cpb, [[start, 0], [start + 1, 1]])
    for i, baud in enumerate(bauds):
        for fmt in vectors.FORMATS:
            yield emit(f"rate-{i}-{fmt}", baud, fmt, [rng.randrange(1 << int(fmt[0]))], [0])
    for i in range(count):
        fmt = rng.choice(vectors.FORMATS)
        data = [rng.randrange(1 << int(fmt[0])) for _ in range(rng.randint(1, 4))]
        yield emit(f"random-{i}", rng.choice(bauds), fmt, data, [rng.randrange(4) for _ in data])


class Reference:
    """Twenty-five independent online parity/stop checkers, no codebook or future edges."""

    def __init__(self, cpb):
        self.formats = vectors.hypotheses(rates(cpb))

    def load(self, program):
        self.host = []
        self.output = dict(rx="Z", end="Z")
        self.clock = 0
        self.last = 1
        self.done = False
        self.alive = (1 << len(self.formats)) - 1
        self.waiting = set(range(len(self.formats)))
        self.samples = {}
        return self.output

    def drive(self, pins):
        self.pins = pins

    def schedule(self, i, start, j, parity):
        baud = self.formats[i]["baud"]
        t = start + ((2 * j + 1) * CLOCK + baud) // (2 * baud)
        self.samples.setdefault(t, []).append((i, start, j, parity))

    def step(self, clocks):
        for _ in range(clocks):
            t = self.clock
            self.clock += 1
            if self.done:
                continue
            bit = int(self.pins["rx"])
            # Arm before sampling so a coincident stop cannot rearm on this edge.
            if self.last and not bit:
                for i in self.waiting:
                    self.schedule(i, t, 0, 0)
                self.waiting.clear()
            self.last = bit
            for i, start, j, parity in self.samples.pop(t, ()):
                h = self.formats[i]
                stop = 1 + h["data"] + (h["parity"] != "N")
                if j == 0:
                    good = bit == 0
                elif j <= h["data"]:
                    good = True
                    parity ^= bit
                elif j < stop:
                    good = (bit ^ parity) == (h["parity"] == "O")
                else:
                    good = bit == 1
                if not good:
                    self.alive &= ~(1 << i)
                elif j == stop:
                    self.waiting.add(i)
                else:
                    self.schedule(i, start, j + 1, parity)
            if self.pins["end"] == "1":
                self.host.append((t + 1, "mask", self.alive))
                self.done = True
        return self.output
