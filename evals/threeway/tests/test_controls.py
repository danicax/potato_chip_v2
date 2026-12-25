"""Every mutation starts from an accepted recording and names its intended failure."""

import unittest

from evals.pins import resolve
from evals.threeway import Violation, capture, cases, judge, reference


def drive(trace, pin, start, end, value):
    for t in range(start, end):
        row = trace.ticks[t]
        row[pin] = resolve(trace.wires[pin], value, row[pin].peers)


class Controls(unittest.TestCase):
    def good(self, job, name):
        cpb = 40
        self.case = next(c for c in cases(job, cpb, 0, 0) if c.name == name)
        dut = reference(job, cpb)
        self.trace = capture(self.case, dut)
        self.host = dut.host
        judge(self.case, self.trace, self.host)
        return self.host

    def rejects(self, rule, host=None):
        with self.assertRaises(Violation) as caught:
            judge(self.case, self.trace, self.host if host is None else host)
        self.assertEqual(caught.exception.rule, rule, str(caught.exception))

    def test_i2c_ignored_abort_during_ack(self):
        for slot in (8, 17, 44):
            for phase in ("low", "high"):
                with self.subTest(slot=slot, phase=phase):
                    h = self.good("i2c", f"write-{slot}-{phase}-stuck")
                    timeout = next(t for t, k, _ in h if k == "timeout")
                    self.rejects("i2c-timeout", [r for r in h if r[1] != "timeout"])
                    # Finishes the ACK only when the controller resumes.
                    drive(self.trace, "sda", timeout, timeout + 40, "0")
                    self.rejects("i2c-timeout-release")

    def test_i2c_delimiters_and_recovery(self):
        h = self.good("i2c", "foreign-8-high-restart")
        self.rejects("i2c-start", h[:1] + h[2:])
        h = self.good("i2c", "read-17-high-stop")
        self.rejects("i2c-stop", h[:1] + h[2:])
        h = self.good("i2c", "write-12-low-stop")
        self.rejects("i2c-byte", [r for r in h if r[1] != "byte"])
        self.rejects("i2c-byte", [(t, k, v ^ (k == "byte")) for t, k, v in h])

    def test_i2c_pin_ownership(self):
        self.good("i2c", "write-0")
        t = self.case.changes[0].clock
        drive(self.trace, "sda", t + 1, t + 16, "Z")
        self.rejects("i2c-ack")
        self.good("i2c", "read-1")
        t = next(c.clock for c in self.case.changes if c.rule == "i2c-read")
        drive(self.trace, "sda", t + 1, t + 20, "Z")
        self.rejects("i2c-read")
        self.good("i2c", "foreign-bit0-0")
        # ACK the foreign address, even though the next exchange is correct.
        falls = [i + 1 for i in range(len(self.trace.ticks)-1)
                 if self.trace.ticks[i]["scl"].level == "1"
                 and self.trace.ticks[i + 1]["scl"].level == "0"]
        drive(self.trace, "sda", falls[8] + 1, falls[9] + 1, "0")
        self.rejects("i2c-owner")
        self.good("i2c", "write-1")
        t = self.trace.levels("sda").index("0")
        drive(self.trace, "sda", t, t + 1, "0")  # invisible double sink
        self.rejects("i2c-owner")
        drive(self.trace, "sda", t, t + 1, "1")
        self.rejects("i2c-open-drain")
        self.good("i2c", "write-1")
        drive(self.trace, "scl", 0, 1, "0")
        self.rejects("i2c-stretch")

    def test_uart_first_match_and_wrong_members(self):
        (t, k, mask), = self.good("uart", "ambiguous")
        self.assertGreater(bin(mask).count("1"), 1)
        self.rejects("uart-missing", [(t, k, mask & -mask)])
        self.rejects("uart-extra", [(t, k, (1 << 25) - 1)])
        self.rejects("uart-extra", [(t, k, mask | (1 << 25))])
        self.rejects("uart-mask", [])
        self.rejects("uart-mask-early", [(t-1, k, mask)])
        self.rejects("host-extra", self.host * 2)
        self.rejects("uart-mask", [(t, "byte", mask)])
        drive(self.trace, "rx", 0, 1, "1")
        self.rejects("uart-passive")

    def test_uart_inclusive_end_and_empty_set(self):
        (t, k, mask), = self.good("uart", "tie")
        self.assertEqual(mask, (1 << 20) - 1)
        self.rejects("uart-extra", [(t, k, (1 << 25) - 1)])
        (t, k, mask), = self.good("uart", "none")
        self.assertEqual(mask, 0)
        self.rejects("uart-mask", [(t, "error", 0)])

    def test_usb_any_se0_ends_packet(self):
        for name in ("short-se0", "crossover"):
            with self.subTest(name=name):
                h = self.good("usb", name)
                t = next(i for i, row in enumerate(self.trace.ticks)
                         if row["dp"].level == row["dm"].level == "0")
                self.rejects("usb-eop-early", [(t+1, "eop", 0)] + h)
        h = self.good("usb", "ack")
        # A receiver sees the first SE0 but fails to wait for return to J.
        self.rejects("usb-eop-early", h[:-1] + [(h[-1][0] - 80, "eop", 0)])

    def test_usb_decode_and_recovery(self):
        h = self.good("usb", "stuff")
        # Kept the first stuffed zero after five payload ones plus the SYNC one.
        self.rejects("usb-byte", [(h[0][0], "byte", 0xDF)] + h[1:])
        h = self.good("usb", "seven-ones")
        self.rejects("usb-error", h[:1] + h[2:])
        self.rejects("usb-eop", h[:2] + [(h[1][0]+80, "byte", 0xFF)] + h[2:])
        h = self.good("usb", "cut-11")
        self.rejects("usb-eop", [(h[0][0]-80, "byte", 7)] + h)
        h = self.good("usb", "back-to-back")
        self.rejects("usb-byte", h[:-2])
        self.rejects("usb-eop", h[:-1])
        self.rejects("usb-eop-late", h[:-1] + [(h[-1][0]+80, "eop", 0)])
        drive(self.trace, "dp", 0, 1, "0")
        self.rejects("usb-passive")
