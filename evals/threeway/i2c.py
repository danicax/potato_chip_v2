"""Script an open-drain controller. Never force a high against an ACK."""

from typing import NamedTuple, Optional

from evals.judges import require
from evals.pins import OPEN_DRAIN
from .common import WARMUP, Case, Change, Event

WIRES = dict(scl=OPEN_DRAIN, sda=OPEN_DRAIN)
ADDRESS = 0x52
REPLY = 0xA5
TIMEOUT = 2048


class Slot(NamedTuple):
    peer: str
    target: str = "Z"
    role: str = "data"
    byte: Optional[int] = None  # received write byte committed at this ACK


def bits(value):
    return ["Z" if value & (1 << b) else "0" for b in reversed(range(8))]


def message(data=(), read=0, address=ADDRESS):
    slots = [Slot(b) for b in bits(2 * address + bool(read))]
    if address != ADDRESS:
        return slots + [Slot("Z", "Z", "foreign")]
    slots.append(Slot("Z", "0", "ack"))
    for value in data:
        slots.extend(Slot(b) for b in bits(value))
        slots.append(Slot("Z", "0", "ack", value))
    for i in range(read):
        slots.extend(Slot("Z", b, "read") for b in bits(REPLY))
        slots.append(Slot("0" if i + 1 < read else "Z", "Z", "master-ack"))
    return slots


def valid(cpb):
    return max(1, cpb * 54 // 150)


def check_changes(case, changes):
    """Each required OE transition has a causal edge and a latest legal clock."""
    worst = 0
    for i, (edge, drive, rule) in enumerate(case.changes):
        require(i < len(changes), rule, f"missing SDA {drive} after {edge}")
        t, actual = changes[i]
        if t <= edge:
            require(False, "i2c-owner", f"unexpected SDA {actual} at {t}, next edge {edge}")
        require(actual == drive and t - edge <= valid(case.clocks_per_bit),
                rule, f"expected SDA {drive} after {edge}, saw {actual} at {t}")
        worst = max(worst, t - edge)
    require(len(changes) == len(case.changes), "i2c-owner", "extra SDA change")
    return worst


class Controller:
    def __init__(self, cpb, name, idle):
        self.case = Case("i2c", name, cpb, WIRES)
        self.cpb = cpb
        self.low = cpb * 8 // 15
        self.high = cpb - self.low
        self.peer = self.target = "Z"
        self.case.hold("ZZ", idle)

    def report(self, kind, value=0):
        self.case.events.append(Event(self.case.limit, kind, value, self.cpb))

    def start(self):
        self.report("start")
        self.peer = "0"
        self.case.hold("Z0", self.high)

    def expect(self, drive, rule):
        if drive != self.target:
            self.case.changes.append(Change(self.case.limit, drive, rule))
            self.target = drive

    def fall(self, slot, prepare=None):
        rule = "i2c-" + (slot.role if slot.target == "0" else "release")
        self.expect(slot.target, rule)
        self.case.hold("0" + self.peer, 1)
        # The low-phase request changes the prepared data before SCL rises.
        setup = self.low // 2 if prepare is not None else 1
        if setup > 1:
            self.case.hold("0" + slot.peer, setup - 1)
        self.peer = slot.peer if prepare is None else prepare
        self.case.hold("0" + self.peer, self.low - setup)

    def rise(self, slot, width):
        if slot.byte is not None:
            self.report("byte", slot.byte)
        self.case.hold("Z" + self.peer, width)

    def send(self, slots):
        for slot in slots:
            self.fall(slot)
            self.rise(slot, self.high)

    def delimiter(self, kind, phase="high", slot=Slot("Z")):
        # SDA cannot rise/fall at high SCL unless the target is releasing it.
        assert slot.target == "Z"
        before = "0" if kind == "stop" else "Z"
        if phase == "low":
            self.fall(slot, prepare=before)
        else:
            self.fall(slot._replace(peer=before))
        self.rise(slot, self.high if phase == "low" else self.cpb // 2)
        if kind == "restart":
            self.start()
        else:
            self.report("stop")
            self.peer = "Z"
            self.case.hold("ZZ", 2 * self.cpb)

    def interrupt(self, slots, index, phase, kind):
        self.send(slots[:index])
        slot = slots[index]
        if kind == "stuck":
            self.fall(slot)
            if phase == "high":
                self.rise(slot, self.high)
            level = "Z" if phase == "high" else "0"
            elapsed = self.high if phase == "high" else self.low
            self.case.hold(level + self.peer, TIMEOUT - elapsed)
            self.report("timeout")
            self.expect("Z", "i2c-timeout-release")
            self.case.hold(level + self.peer, self.cpb)
            self.case.hold("0" + self.peer, 1)
            self.peer = "Z"
            self.case.hold("0Z", self.low - 1)
            self.case.hold("ZZ", self.cpb)
        else:
            # A sink masks an attempted delimiter. Exercise the attempt anyway,
            # then retry in the first released cell, even across read zeros.
            if slot.target == "0":
                before, after = ("0", "Z") if kind == "stop" else ("Z", "0")
                self.fall(slot._replace(peer=before))
                if phase == "high":
                    self.rise(slot, self.high)
                    self.peer = after
                    self.case.hold("Z" + after, self.high)
                else:
                    self.peer = after
                    self.case.hold("0" + after, self.low)
                    self.rise(slot, self.high)
                index += 1
                while index < len(slots) and slots[index].target == "0":
                    self.send([slots[index]])
                    index += 1
                slot = slots[index] if index < len(slots) else Slot("Z")
            self.delimiter(kind, phase, slot)
        if kind != "restart":
            self.start()

    def finish(self, slots):
        self.send(slots)
        self.delimiter("stop")
        return self.case


def cases(cpb, rng, count):
    if cpb > TIMEOUT // 2:
        raise ValueError("I2C period too long for the scaled watchdog")

    def begin(name):
        bus = Controller(cpb, name, WARMUP + cpb + rng.randrange(cpb))
        bus.start()
        return bus

    for n in range(5):
        yield begin(f"write-{n}").finish(message([rng.randrange(256) for _ in range(n)]))
    for n in (1, 2):
        yield begin(f"read-{n}").finish(message(read=n))
    for bit in range(7):
        for read in (0, 1):
            bus = begin(f"foreign-bit{bit}-{read}")
            bus.send(message(address=ADDRESS ^ (1 << bit), read=read))
            bus.delimiter("stop")
            bus.start()
            yield bus.finish(message([0x96]))

    # A near miss on each level must neither fire the watchdog nor lose an ACK.
    for phase in ("low", "high"):
        bus = begin(f"long-{phase}")
        slots = message([0x3C])
        bus.send(slots[:8])
        bus.fall(slots[8])
        if phase == "low":
            bus.case.hold("0Z", TIMEOUT - 1 - bus.low)
        bus.rise(slots[8], TIMEOUT - 1 if phase == "high" else bus.high)
        yield bus.finish(slots[9:])

    # Address, all four data bytes and every ninth pulse. Also exercise read
    # ownership, master ACK/NACK and an unmasked ninth pulse on a foreign address.
    for mode, slots, first in [
        ("write", message([0x00, 0xFF, rng.randrange(256), 0x69]), 0),
        ("read", message(read=2), 0),
        ("foreign", message(address=0x53), 8),
    ]:
        for i in range(first, len(slots)):
            for phase in ("low", "high"):
                for kind in ("stop", "restart", "stuck"):
                    bus = begin(f"{mode}-{i}-{phase}-{kind}")
                    bus.interrupt(slots, i, phase, kind)
                    yield bus.finish(message([rng.randrange(256)]))

    for i in range(count):
        slots = message([rng.randrange(256) for _ in range(rng.randrange(5))])
        bus = begin(f"random-{i}")
        bus.interrupt(slots, rng.randrange(len(slots)), rng.choice(("low", "high")),
                      rng.choice(("stop", "restart", "stuck")))
        yield bus.finish(message(read=1) if i % 2 else message([rng.randrange(256)]))


class Reference:
    """Edge-driven target. Only resolved SCL and SDA enter this state machine."""

    def __init__(self, cpb):
        pass

    def load(self, program):
        self.host = []
        self.clock = 0
        self.stage = "idle"
        self.prev = ("1", "1")
        self.output = dict(scl="Z", sda="Z")
        return self.output

    def drive(self, pins):
        self.pins = pins

    def step(self, clocks):
        for _ in range(clocks):
            scl, sda = self.pins["scl"], self.pins["sda"]
            old_clk, old_data = self.prev
            self.prev = scl, sda
            t = self.clock
            self.clock += 1
            if old_clk == scl == "1" and old_data != sda:
                if sda == "0":
                    self.stage = "address"
                    self.word = self.pos = 0
                    self.edge = t
                    self.host.append((t + 1, "start", 0))
                elif self.stage != "idle":
                    self.stage = "idle"
                    self.host.append((t + 1, "stop", 0))
            elif self.stage != "idle":
                if scl != old_clk:
                    self.edge = t
                    if scl == "0":
                        self.output["sda"] = self.transmit()
                    else:
                        self.receive(int(sda), t)
                elif t - self.edge == TIMEOUT:
                    self.stage = "idle"
                    self.output["sda"] = "Z"
                    self.host.append((t + 1, "timeout", 0))
        return self.output

    def transmit(self):
        if self.pos == 8 and self.stage in ("address", "write"):
            return "0" if self.stage == "write" or self.word >> 1 == ADDRESS else "Z"
        if self.stage == "read" and self.pos < 8:
            return "Z" if REPLY & (128 >> self.pos) else "0"
        return "Z"

    def receive(self, bit, t):
        if self.pos < 8:
            self.word = 2 * self.word + bit
            self.pos += 1
            return
        if self.stage == "address":
            self.stage = "ignore"
            if self.word >> 1 == ADDRESS:
                self.stage = "read" if self.word & 1 else "write"
        elif self.stage == "write":
            self.host.append((t + 1, "byte", self.word))
        elif self.stage == "read" and bit:
            self.stage = "ignore"
        self.word = self.pos = 0
