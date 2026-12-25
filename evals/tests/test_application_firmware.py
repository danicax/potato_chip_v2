"""Independent pin-level tests for the T-043 firmware. No driver wheels needed."""
import unittest
from random import Random

from arch.firmware import inject, parallel_io, sensor, tracking
from chip.asm import image
from evals.judges import Violation
from evals.lab import cases
from evals.lab.contract import Case, judge
from evals.lab.firmware_bus import FirmwareBus
from evals.lab.flags import explicit_flags
from evals.lab.parallel import program
from evals.lab.s13 import capture
from evals.lab.traffic import uart_in


def read(bus, address, register, count=2):
    if not bus.try_lock():
        raise AssertionError("locked bus")
    try:
        return int.from_bytes(bus.transfer(address, bytes([register]), count), "big")
    finally:
        bus.unlock()


class ApplicationFirmware(unittest.TestCase):
    def test_alternate_addresses_and_streams(self):
        rng = Random(0x1c)
        left = [rng.randrange(65536) for _ in range(4)]
        right = [rng.randrange(65536) for _ in range(3)]
        bus = FirmwareBus(sensor.mcp9808({0x1f: left, 0x19: right}), 137)
        for i in range(5):
            with self.assertRaises(OSError):
                read(bus, 0x18, 5)
            for a, seq in ((0x19, right), (0x1f, left)):
                self.assertEqual(read(bus, a, 6), 0x54)
                self.assertEqual(read(bus, a, 5), seq[min(i, len(seq)-1)])
                self.assertEqual(read(bus, a, 7), 0x400)
        bus.check()

    def test_nacks_do_not_consume_a_sample_or_leak_to_a_retry(self):
        bus = FirmwareBus(sensor.mcp9808({0x1a: [0x1234, 0x5678, 0x9abc]}), 120)
        for stage, expected in zip(("pointer", "read", "write"), (0x1234, 0x5678, 0x9abc)):
            bus.arm_nack(stage)
            with self.assertRaises(OSError):
                read(bus, 0x1a, 5)
            self.assertEqual(read(bus, 0x1a, 5), expected)
        bus.check(rtl=True)

    def test_short_read_releases_and_an_invalid_pointer_is_refused(self):
        bus = FirmwareBus(sensor.mcp9808({0x1c: [0x809f]}), 120)
        self.assertEqual(read(bus, 0x1c, 5, 1), 0x80)
        with self.assertRaises(OSError):
            read(bus, 0x1c, 0xff)
        self.assertEqual(read(bus, 0x1c, 7), 0x400)
        bus.check()

    def test_table_capacity_and_bad_configurations(self):
        image(("scl", "sda"), sensor.mcp9808({0x18: range(250)}))
        for invalid in ({}, {0x17: [1]}, {0x18: []}, {0x18: [65536]}, {0x18: range(251)},
                        {0x18: [1], 0x19: [2], 0x1a: [3]}):
            with self.assertRaises(ValueError):
                sensor.mcp9808(invalid)
        for action in (lambda: inject.pulse("sda", 5, 1), lambda: inject.pulse("tx", 64, 2),
                       lambda: inject.stuck(0), lambda: inject.stuck(10), lambda: inject.read_rom(b"", 3),
                       lambda: inject.read_rom(bytes(7), 64), lambda: parallel_io.board(256)):
            with self.assertRaises(ValueError):
                action()

    def test_alarm_profile_conflict_remains_visible(self):
        original = {c.name: c for c in cases() if c.name.startswith("foreign-")}
        for c in explicit_flags():
            old = original[c.name]
            self.assertEqual(old.stimulus(), c.stimulus())
            self.assertEqual(old.outputs, c.outputs)
            self.assertEqual(old.records, c.records)
            with self.assertRaises(Violation):
                judge(old, capture(old.stimulus(), program(old.profile)))
            judge(c, capture(c.stimulus(), program(c.profile)))

    def test_pulses_rearm_and_wrap(self):
        for delay, width in ((6, 1), (23, 2), (83, 7)):
            c = Case("control", "wrap", "pulse", 65900, ("trigger", "scl"))
            c.drive("trigger", 0, "0")
            for tick in (80, 65533, 65700):
                c.drive("trigger", tick, "1")
                c.drive("trigger", tick + 4, "0")
                c.expect("scl", tick+delay, tick+delay, "0")
                c.expect("scl", tick+delay+width, tick+delay+width, "Z")
            judge(c, capture(c.stimulus(), inject.pulse("scl", delay, width)))

    def test_non_rom_command_sends_no_serial_or_crc(self):
        c = Case("control", "wrong-command", "rom", 85000, ("dq",))
        c.drive("dq", 245, "0")
        c.drive("dq", 24245, "Z")
        c.expect("dq", 25445, 25645, "0")
        c.expect("dq", 29545, 29745, "Z")
        for i in range(10):
            t = 50000 + 3340 * i
            c.drive("dq", t, "0")
            c.drive("dq", t + 128, "Z")
        judge(c, capture(c.stimulus(), inject.read_rom(bytes(range(7)), 2)))

    def test_bridge_unseen_data_and_timing(self):
        pins = ("rx", "tx", "cs", "sclk", "mosi", "miso")
        c = Case("control", "duplex", "bridge", 5000, pins)
        transfers = [(180, 0x00, 0xff), (620, 0x81, 0x18), (1103, 0x7e, 0x99),
                     (1666, 0xff, 0x00), (2441, 0x55, 0xaa), (2911, 0x33, 0x66)]
        for start, payload, reply in transfers:
            uart_in(c, start, payload, [40]*10, report=False)
            for j in range(8):
                c.drive("miso", start + 429 + j*20, str(reply >> (7-j) & 1))
        tr = capture(c.stimulus(), parallel_io.bridge(), rtl=True)
        self.assertFalse(tr.fault or tr.late or tr.lost or tr.records)
        def sample(pin, clock):
            return next(v for t, v in reversed(tr.drives[pin]) if t <= clock)
        rises = [t for t, v in tr.drives["sclk"] if v == "1"]
        self.assertEqual(len(rises), len(transfers)*8)
        for i, (start, payload, reply) in enumerate(transfers):
            edges = rises[i*8:i*8+8]
            self.assertTrue(all(sample("cs", t) == "0" for t in edges))
            self.assertEqual(payload, int("".join(sample("mosi", t) for t in edges), 2))
            self.assertEqual(sample("mosi", edges[-1]+25), "Z")
            serial = [sample("tx", start + 644 + 40*j) for j in range(10)]
            self.assertEqual(serial[::9], ["0", "1"])
            self.assertEqual(reply, int("".join(serial[8:0:-1]), 2))

    def test_tracker_all_byte_values_with_no_gaps(self):
        from evals.lab.cold import stream
        for period in (38, 39, 40, 41, 42):
            c = stream(period)
            judge(c, capture(c.stimulus(), tracking.program()))

    def test_live_spi_peer_detects_late_data(self):
        from evals.lab.bridge_peer import trial
        for phase in (0, 1):
            self.assertEqual(trial(19, 8, False, interval=441, phase=phase)["wrongReplies"], 0)
            self.assertGreater(trial(19, 15, False, interval=441, phase=phase)["wrongReplies"], 0)

    def test_faults_and_parallel_smoke(self):
        bank = {c.name: c for c in cases()}
        for name in ("sda-pulse--3-1", "stuck-9-120", "board-high-spi-uart-10-0",
                     "ramp--1-2.1-1", "ramp-1-4-1", "id-temp-120--1"):
            with self.subTest(name=name):
                c = bank[name]
                judge(c, capture(c.stimulus(), program(c.profile), rtl=True))
