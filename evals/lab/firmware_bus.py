"""Run a real controller against an S13 firmware image on the lane model.

The application and driver see only acknowledgements and sampled bus values.
The optional RTL pass replays exactly those pad and host inputs.
"""
from arch.lanes import Lanes, PACE
from arch.firmware.sensor import mcp9808
from chip import cosim
from chip.asm import image
from .bus import Master
from .contract import Trace

PINS = ("scl", "sda")


class FirmwareBus(Master):
    def __init__(self, code, period):
        super().__init__(None, period)
        image(PINS, code)
        self.code = code
        self.m = Lanes(PINS, most=4, together=True)
        self.out = self.m.load(code)
        self.prev = dict.fromkeys(PINS, "Z")
        self.pads = []
        self.says = {}
        self.trace = Trace(0, {p: [] for p in PINS}, [])
        self.hold("Z", "Z", 320)

    def hold(self, clk, data, duration):
        for name, value in (("scl", clk), ("sda", data)):
            seq = self.inputs[name]
            if (seq[-1][1] if seq else "Z") != value:
                seq.append((self.m.cycle, value))
        self.sda = data
        for _ in range(duration):
            if self.out["scl"] != "Z" or self.out["sda"] not in ("0", "Z"):
                raise AssertionError(f"illegal bus ownership at {self.m.cycle}")
            for pin in PINS:
                if self.out[pin] != self.prev[pin]:
                    self.trace.drives[pin].append((self.m.cycle, self.out[pin]))
            line = int(data == self.out["sda"] == "Z")
            clock = int(clk == "Z")
            self.pads.append([clock, line, 1, 1, 1, 1, 1])
            self.m.drive({"scl": str(clock), "sda": str(line)})
            message = self.says.get(self.m.cycle - 2)
            if message is not None:
                self.m.write(*message[1:])
            self.prev, self.out = self.out, self.m.step(1)
        self.trace.clocks = self.m.cycle
        return line

    def arm_nack(self, stage):
        """The board host writes one command between transactions, no reload."""
        if self.locked or self.out["sda"] != "Z":
            raise RuntimeError("arm faults only between transactions")
        value = {"write": 1, "pointer": 2, "read": 3}[stage]
        self.says[self.m.cycle] = (False, 1, value)
        self.hold("Z", "Z", 8)

    def check(self, rtl=False):
        if self.locked or self.out != dict.fromkeys(PINS, "Z"):
            raise AssertionError("master or target still holds the bus")
        if self.m.host or self.m.faults or self.m.full is not None or any(c.late for c in self.m.contexts):
            raise AssertionError("unexpected host data, fault, overflow or missed deadline")
        if rtl:
            large = len(self.pads) > 65536
            flags = (f"-Pbench.ROOM={len(self.pads) + cosim.DRAIN}",) if large else ()
            replay = cosim.compare(cosim.rename(self.code, PINS), self.pads, exe=cosim.build(flags=flags),
                                   says=self.says, room=large, pace=PACE)
            if replay.host or replay.faults or replay.full is not None or any(c.late for c in replay.contexts):
                raise AssertionError("unexpected replay diagnostics")


def exercise(driver, rtl=False):
    from .sensor import sensor_cases
    from .driver import verify

    bank = {c.name: c for c in sensor_cases()}
    clocks = 0
    for period in (120, 480):
        for raw in (-640, -1, 0, 1, 401, 2000):
            bus = FirmwareBus(mcp9808({0x18: [0xe000 | (raw & 8191)]}), period)
            device = driver(bus)
            if device.temperature != raw / 16:
                raise AssertionError((period, raw))
            bus.check(rtl)
            verify(bank[f"id-temp-{period}-{raw}"], bus)
            clocks += len(bus.pads)
    for change in (dict(manufacturer=0x55), dict(device=0x0500)):
        bus = FirmwareBus(mcp9808({0x18: [0]}, **change), 120)
        try:
            driver(bus)
        except ValueError as e:
            if "Unable to find MCP9808" not in str(e):
                raise
        else:
            raise AssertionError("driver accepted an incorrect part")
        bus.check(rtl)
        clocks += len(bus.pads)

    # Two different addresses, with an independent sequence on each.
    bus = FirmwareBus(mcp9808({0x18: [401, 8191, 0, 1], 0x1b: [64, 32]}), 120)
    a, b = driver(bus), driver(bus, address=0x1b)
    if [a.temperature, b.temperature, a.temperature, b.temperature] != [25.0625, 4, -0.0625, 2]:
        raise AssertionError("register streams contaminated each other")
    for stage, expected in zip(("write", "pointer", "read"), (0, 0.0625, 0.0625)):
        bus.arm_nack(stage)
        try:
            _ = a.temperature
        except OSError as e:
            if str(e) != "I2C NACK":
                raise
        else:
            raise AssertionError(f"missed NACK at {stage}")
        if bus.locked or a.temperature != expected or b.temperature != 2:
            raise AssertionError(f"driver retry failed after {stage}")
    bus.check(rtl)
    return clocks + len(bus.pads)


if __name__ == "__main__":
    import argparse
    from .driver import load_driver
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rtl", action="store_true")
    args = p.parse_args()
    count = exercise(load_driver(), args.rtl)
    print("Adafruit MCP9808 on S13 firmware:", count, "pad clocks", "plus Verilog replay" if args.rtl else "on model")
    print("12 signed readings, 2 rejected identities, 2 independent targets and 3 live NACK/retry stages passed")
