"""Simultaneous buses, precise timeout races and a corrupt 1-Wire serial number."""
from evals.real.onewire.judge import crc
from evals.threeway.i2c import Controller, message, Slot, TIMEOUT

from .contract import Case
from .sensor import from_bus, request
from .traffic import concurrent_cases, uart_in


def deadlines():
    # An acknowledged write ends with STOP one clock before, on, or after the
    # watchdog deadline. The UART record competes with that decision.
    for bit in (120, 480):
        for offset in (-2, -1, 0, 1, 2):
            bus = Controller(bit, "race", 512)
            bus.start()
            bus.send(message([0x24]))
            bus.fall(Slot("0"))
            bus.rise(Slot("0"), min(TIMEOUT + offset, TIMEOUT))
            deadline = bus.case.limit - min(offset, 0)
            if offset > 0:
                bus.report("timeout")
                bus.case.hold("Z0", offset)
            else:
                bus.report("stop")
            bus.peer = "Z"
            bus.case.hold("ZZ", 2 * bit)
            bus.start()
            raw = bus.finish(message([0xa1]))
            c = from_bus(raw, "concurrent", f"stop-race-{bit}-{offset}", "i2c+uart", True, ("rx",))
            uart_in(c, deadline - 380, 0xc9, [40] * 10)
            yield c


def full_board():
    # No split runs. All seven pins and one shared host stream, with SPI
    # and UART reports competing with the I2C watchdog after a held ACK.
    for phase in ("low", "high"):
        bus = Controller(120, "held", 320)
        bus.start()
        bus.interrupt(message([0x62]), 17, phase, "stuck")
        raw = bus.finish(message([0x37]))
        timeout = next(e.clock for e in raw.events if e.kind == "timeout")
        for pair in concurrent_cases():
            if int(pair.name.rsplit("-", 1)[-1]) not in (0, 8):
                continue
            c = from_bus(raw, "seven pins", f"board-{phase}-{pair.name}", "i2c+spi+uart", True, pair.pins)
            shift = timeout - 720
            for pin in pair.pins:
                for t, value in pair.inputs[pin]:
                    c.drive(pin, t + shift if t else 0, value)
                for w in pair.outputs[pin]:
                    c.expect(pin, w.first + shift, w.last + shift, w.value)
            for w in pair.records:
                c.report(w.first + shift, w.last + shift, *w.value)
            yield c
    for address in range(0x19, 0x20):
        bus = Controller(120, "multi", 320)
        # Same pointer on two addresses, distinct values, then read back
        # the first. A target sharing its register bank fails this trace.
        for addr, data in ((0x18, 0x40), (address, 0x1ff0), (0x18, 0x40)):
            request(bus, addr, 5, data)
        yield from_bus(bus.case, "sensor", f"two-addresses-{address}", f"dual/{address}")


def rom_faults():
    # DS2401-style presence and Read ROM. An injector impersonates a
    # 1-Wire target. Corrupt one bit in each byte in turn. A second request
    # after reset must always return a valid serial number.
    body = bytes.fromhex("01 12 34 56 78 9a bc")
    good = body + bytes([crc(body)])
    for index in range(8):
        c = Case("inject", f"rom-corrupt-{index}", f"rom/{index}", 610000, ("dq",))
        for attempt in range(2):
            reset = 200 + 300000 * attempt
            up = reset + 24000
            c.drive("dq", reset, "0")
            c.drive("dq", up, "Z")
            c.expect("dq", up + 1200, up + 1400, "0")
            c.expect("dq", up + 5300, up + 5500, "Z")
            first = up + 24000
            for i in range(8):
                t = first + i * 3360
                c.drive("dq", t, "0")
                c.drive("dq", t + (240 if 0x33 >> i & 1 else 2880), "Z")
            for i in range(64):
                t = first + (8 + i) * 3360
                c.drive("dq", t, "0")
                c.drive("dq", t + 96, "Z")
                bit = good[i//8] >> (i % 8) & 1
                if not attempt and i == 9 * index:
                    bit ^= 1
                if not bit:
                    c.expect("dq", t + 48, t + 48, "0")
                    c.expect("dq", t + 800, t + 1600, "Z")
        yield c
