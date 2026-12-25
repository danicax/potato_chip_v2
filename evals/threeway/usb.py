"""Low-speed upstream link. USB 2.0 sections and limits are listed in README.md."""

from evals.pins import PUSH_PULL
from .common import WARMUP, Case, Event

WIRES = dict(dp=PUSH_PULL, dm=PUSH_PULL)
J, K, SE0 = "01", "10", "00"


def encode(payload, corrupt=False):
    """Line bits paired with obligations from the *sender's* original bytes."""
    symbols = [(0, None)] * 7 + [(1, None)]  # SYNC
    ones = 1
    failed = False
    for value in payload:
        for j in range(8):
            bit = (value >> j) & 1
            event = ("byte", value) if j == 7 and not failed else None
            symbols.append((bit, event))
            ones = ones + 1 if bit else 0
            if ones == 6:
                if corrupt and not failed:
                    symbols.append((1, ("error", 0)))
                    failed = True
                else:
                    symbols.append((0, None))
                ones = 0
    assert not corrupt or failed
    return symbols


def crossings(symbols, cpb, permille, jitter, rng):
    """Map NRZI edge indices and final SE0 to pad clocks relative to SOP.

    TUDJ1/2 include the rate error. Constrain intervals, not individual edges
    independently. A pair spans two adjacent transition intervals (Fig 7-49).
    """
    adjacent = 95 * 3 * cpb // 2000
    paired = 150 * 3 * cpb // 2000
    times = {}
    errors = []
    for i, (bit, _) in enumerate(symbols):
        if bit:
            continue
        nominal = i * cpb
        drift = round(nominal * 1000 / (1000 + permille)) - nominal
        offset = drift
        if errors:
            lo, hi = errors[-1] - adjacent, errors[-1] + adjacent
            if len(errors) >= 2:
                lo = max(lo, errors[-2] - paired)
                hi = min(hi, errors[-2] + paired)
            if jitter == "limits":
                # Walk to both paired limits without exceeding the next-edge limit.
                step = min(paired, 2 * adjacent)
                pattern = (0, adjacent, step, step - adjacent)
                k = len(errors) % 8
                offset = pattern[k % 4] * (1 if k < 4 else -1)
            elif jitter:
                offset += rng.randint(-adjacent, adjacent)
            offset = min(hi, max(lo, offset))
        times[i] = nominal + offset
        errors.append(offset)
    # Differential-to-SE0 skew TLDEOP is asymmetric, -40 to +100 ns.
    n = len(symbols) * cpb
    drift = round(n * 1000 / (1000 + permille)) - n
    times[len(symbols)] = n + min(errors[-1] + 3 * cpb // 20,
                                  max(errors[-1] - 3 * cpb // 50, drift))
    return times


def packet(case, rng, payload, *, cut=None, corrupt=False, permille=0,
           jitter=False, dip=0, eop=None):
    cpb = case.clocks_per_bit
    symbols = encode(payload, corrupt)[:cut]
    times = crossings(symbols, cpb, permille, jitter, rng)
    start = case.limit
    state = J
    last = 0
    for i, (bit, event) in enumerate(symbols):
        if not bit:
            edge = start + times[i]
            if i:
                # Model a brief SE0 centred on a data crossover, never on SOP.
                width = dip if i == 8 else 0
                case.hold(state, edge - width // 2 - case.limit)
                if width:
                    case.hold(SE0, width)
            state = K if state == J else J
            last = i
        if event:
            # A one has no edge. Use its logical boundary from the last
            # crossing, with the sender's rate, as the decision origin.
            t = start + times[last] + round((i - last) * cpb * 1000 / (1000 + permille))
            case.events.append(Event(t, *event, 2 * cpb))
    case.hold(state, start + times[len(symbols)] - case.limit)
    case.hold(SE0, eop if eop is not None else 2 * cpb)
    case.events.append(Event(case.limit, "eop", 0, 2 * cpb))
    case.hold(J, 2 * cpb)  # includes the J bit of EOP and interpacket idle


def cases(cpb, rng, count):
    def build(name, payload, follow=False, **kwargs):
        case = Case("usb", name, cpb, WIRES)
        case.hold(J, WARMUP + 3 * cpb + rng.randrange(cpb))
        packet(case, rng, payload, **kwargs)
        if follow:
            packet(case, rng, bytes([0xD2]))  # ACK PID, shortest legal gap
        case.hold(J, 2 * cpb)
        return case

    yield build("ack", b"\xd2")
    yield build("stuff", b"\xff\x7e\xfc")
    yield build("back-to-back", b"\x00\xff", follow=True)
    yield build("seven-ones", b"\x00\xff\x00\xa5", corrupt=True, follow=True)
    yield build("sync-stuff-error", b"\xff\x00", corrupt=True, follow=True)
    yield build("short-se0", b"\x00\x96", dip=1)
    yield build("crossover", b"\x00\xa5", dip=cpb * 63 // 200)
    yield build("short-eop", b"\xd2", eop=(201 * cpb + 199) // 200)
    yield build("source-min", b"\xd2", eop=(15 * cpb + 7) // 8)
    yield build("source-max", b"\xd2", eop=9 * cpb // 4)
    yield build("jitter-limits", b"\x00\x00\x00", jitter="limits")

    # All physical boundaries, including within SYNC, immediately before
    # and after inserted zeros, with an independent recovery packet each time.
    data = b"\xff\xfc\x96"
    for cut in range(1, len(encode(data)) + 1):
        yield build(f"cut-{cut}", data, cut=cut, follow=True)

    # Long enough that sampling from SOP alone slips by more than half a bit.
    for d in (-15, 0, 15):
        for jitter in (False, True):
            yield build(f"rate-{d}-jitter-{int(jitter)}", b"\xff\x00\x7e\x55\xfc\x81\x44\xd2",
                        permille=d, jitter=jitter, follow=True)
    for i in range(count):
        data = bytes(rng.randrange(256) for _ in range(rng.randint(1, 8)))
        yield build(f"random-{i}", data, cut=rng.randint(8, len(encode(data))),
                    permille=rng.randint(-15, 15), jitter=True, follow=True)


class Reference:
    """Rephase at each differential transition and sample near bit centre."""

    def __init__(self, cpb):
        self.cpb = cpb

    def load(self, program):
        self.output = dict(dp="Z", dm="Z")
        self.host = []
        self.clock = self.zeros = 0
        self.active = False
        self.prev = J
        return self.output

    def drive(self, pins):
        self.pins = pins

    def step(self, clocks):
        for _ in range(clocks):
            t = self.clock
            self.clock += 1
            state = self.pins["dp"] + self.pins["dm"]
            if state == SE0:
                self.zeros += 1
                continue
            if self.zeros > self.cpb // 2 and state == J:
                if self.active:
                    self.host.append((t + 1, "eop", 0))
                self.active = False
                self.prev = J
            self.zeros = 0
            if state != self.prev:
                if not self.active:
                    self.active = True
                    self.sampled = J
                    self.bad = False
                    self.sync = 8
                    self.ones = self.word = self.n = 0
                self.prev = state
                self.due = t + self.cpb // 2
            if self.active and t == self.due:
                self.due += self.cpb
                self.receive(int(state == self.sampled), t)
                self.sampled = state
        return self.output

    def receive(self, bit, t):
        if self.bad:
            return
        if self.ones == 6:
            self.ones = 0
            if bit:
                self.host.append((t + 1, "error", 0))
                self.bad = True
            return
        self.ones = self.ones + 1 if bit else 0
        if self.sync:
            self.sync -= 1
            return
        self.word |= bit << self.n
        self.n += 1
        if self.n == 8:
            self.host.append((t + 1, "byte", self.word))
            self.word = self.n = 0
