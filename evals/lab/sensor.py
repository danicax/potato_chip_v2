"""MCP9808 read subset, plus a separate programmable open-drain fault source."""
from evals.threeway.i2c import Controller, Slot, bits, valid
from .contract import Case


def from_bus(bus, family, name, profile, host=False, extra=()):
    """Reuse the audited master waveform. The target must release between slots."""
    c = Case(family, name, profile, bus.limit, ("scl", "sda") + extra)
    t = 0
    for end, levels in bus.runs:
        for pin, value in zip(c.pins, levels):
            c.drive(pin, t, value)
        t = end
    for edge, level, _ in bus.changes:
        c.expect("sda", edge + 1, edge + valid(bus.clocks_per_bit), level)
    if host:
        for t, kind, data, budget in bus.events:
            c.report(t + 1, t + budget, kind, data)
    return c


def request(bus, address, reg=None, word=None, nack=None):
    """One controller transaction, with a combined write/read for a register."""
    def send(byte, stage):
        bus.send([Slot(x) for x in bits(byte)] + [Slot("Z", "Z" if nack == stage else "0")])
        return nack != stage

    bus.start()
    if send(2 * address, "write") and reg is not None and send(reg, "pointer"):
        bus.delimiter("restart")
        if send(2 * address + 1, "read"):
            for high in (True, False):
                bus.send([Slot("Z", x) for x in bits((word >> (8 if high else 0)) & 255)])
                bus.send([Slot("0" if high else "Z")])
    bus.delimiter("stop")


def sensor_cases():
    # The three top bits are status flags. The driver must mask them.
    for cpb in (480, 120):
        for raw in (-640, -1, 0, 1, 401, 2000):
            bus = Controller(cpb, "sensor", 320)
            request(bus, 0x18)
            request(bus, 0x18, 6, 0x0054)
            request(bus, 0x18, 7, 0x0400)
            request(bus, 0x18, 5, (raw & 0x1fff) | 0xe000)
            yield from_bus(bus.case, "sensor", f"id-temp-{cpb}-{raw}", f"sensor/{raw}")
    for bit in range(7):
        bus = Controller(120, "sensor", 320)
        request(bus, 0x18 ^ (1 << bit), nack="write")
        request(bus, 0x18, 5, 0x0191)
        yield from_bus(bus.case, "sensor", f"foreign-{bit}", "sensor/401")
    for stage in ("write", "pointer", "read"):
        bus = Controller(120, "nack", 320)
        request(bus, 0x18, 5, nack=stage)
        request(bus, 0x18, 5, 0x0191)
        yield from_bus(bus.case, "inject", "nack-" + stage, "nack/" + stage)
    # Re-reading a static register would pass a one-shot test. Force state
    # changes, a repeated value, two sign transitions and a stale-value trap.
    bus = Controller(120, "sequence", 320)
    for word in (0x0191, 0x1fff, 0x1fff, 0, 0x0001):
        request(bus, 0x18, 5, word)
    yield from_bus(bus.case, "sensor", "live-sequence", "sensor/sequence")


def injection_cases():
    # A trigger edge requests a precisely placed pull-down on a released line.
    # A separate controller sample marker identifies the boundary under test.
    for pin in ("sda", "scl"):
        for offset in range(-3, 4):
            for width in (1, 2, 3):
                c = Case("inject", f"{pin}-pulse-{offset}-{width}",
                         f"pulse/{pin}/{offset}/{width}", 440, ("trigger", "sample", "scl", "sda"))
                c.drive("trigger", 0, "0")
                c.drive("trigger", 256, "1")
                c.drive("sample", 0, "0")
                c.drive("sample", 320, "1")
                t = 320 + offset
                c.expect(pin, t, t, "0")
                c.expect(pin, t + width, t + width, "Z")
                yield c
    # Recovery clocks after a hung slave. The injector must release during
    # the low phase after exactly the selected rising edge, then stay off.
    for release in range(1, 10):
        for period in (120, 480):
            c = Case("inject", f"stuck-{release}-{period}", f"stuck/{release}",
                     512 + 12 * period, ("trigger", "scl", "sda"))
            c.drive("trigger", 0, "0")
            c.drive("trigger", 256, "1")
            c.expect("sda", 257, 300, "0")
            for i in range(10):
                t = 400 + i * period
                c.drive("scl", t, "0")
                c.drive("scl", t + period // 2, "Z")
            t = 400 + release * period
            c.expect("sda", t + 1, t + period // 3, "Z")
            # Finish with STOP, without concealing the required release.
            c.drive("scl", 400 + 10 * period, "0")
            c.drive("sda", 410 + 10 * period, "0")
            c.drive("scl", 400 + 10 * period + period // 2, "Z")
            c.drive("sda", 400 + 11 * period, "Z")
            yield c
