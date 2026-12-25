"""Calibration, coverage and end-to-end capture on real Backend calls."""

import unittest

from evals.pins import resolve
from evals.threeway import CLOCK, NOMINAL, Violation, capture, cases, judge, reference


class Jobs(unittest.TestCase):
    def test_all_references(self):
        for job, nominal in NOMINAL.items():
            for cpb in (nominal, 8):
                device = reference(job, cpb)
                names = set()
                for c in cases(job, cpb, 83, 3):
                    with self.subTest(job=job, cpb=cpb, case=c.name):
                        self.assertNotIn(c.name, names)
                        names.add(c.name)
                        trace = capture(c, device)
                        self.assertEqual(trace.clock_hz, CLOCK)
                        delay = judge(c, trace, device.host)
                        self.assertGreaterEqual(delay, 1)
                        if job != "usb":
                            self.assertEqual(delay, 1)
                        del trace
                self.assertEqual(len(names), {"i2c": 461, "uart": 34, "usb": 51}[job] + 3)

    def test_seed_and_count(self):
        for job in NOMINAL:
            a = list(cases(job, 32, 7, 2))
            self.assertEqual(a, list(cases(job, 32, 7, 2)))
            self.assertEqual(a[:-2], list(cases(job, 32, 7, 0)))
            self.assertNotEqual(a, list(cases(job, 32, 8, 2)))
            self.assertNotEqual(a, list(cases(job, 33, 7, 2)))
        for args in [("bad", 32, 0, 1), ("uart", 0, 0, 1), ("usb", 40, 0, -1)]:
            with self.assertRaises(ValueError):
                list(cases(*args))

    def test_i2c_sweep(self):
        by_name = {c.name: c for c in cases("i2c", 150, 0, 0)}
        for n in range(5):
            self.assertEqual([e.kind for e in by_name[f"write-{n}"].events],
                             ["start"] + ["byte"] * n + ["stop"])
        for mode, length in (("write", 45), ("read", 27)):
            for i in range(length):
                for phase in ("low", "high"):
                    for kind in ("stop", "restart", "stuck"):
                        c = by_name[f"{mode}-{i}-{phase}-{kind}"]
                        self.assertEqual([e.kind for e in c.events[-3:]], ["start", "byte", "stop"])
                        if kind == "stuck":
                            self.assertEqual(c.events[-4].kind, "timeout")
                            t = c.events[-4].clock
                            level = next(v[0] for end, v in c.runs if end > t)
                            self.assertEqual(level, "0" if phase == "low" else "Z")
        self.assertEqual(by_name["write-17-low-stuck"].events[1].kind, "timeout")
        self.assertEqual(by_name["write-17-high-stuck"].events[1].kind, "byte")

    def test_decision_clock_and_capture_integrity(self):
        c = next(cases("i2c", 150, 0, 0))
        dut = reference("i2c", 150)
        trace = capture(c, dut)
        self.assertEqual(trace.export()["clock_hz"], 60_000_000)
        trace.clock_hz = 30_000_000
        with self.assertRaisesRegex(Violation, "capture-clock"):
            judge(c, trace, dut.host)
        trace.clock_hz = CLOCK
        # Worst over host and pin changes, not the last record or an average.
        t, k, v = dut.host[0]
        dut.host[0] = (t + 9, k, v)
        self.assertEqual(judge(c, trace, dut.host), 10)
        edge = c.changes[0].clock
        released = resolve(c.wires["sda"], "Z", {"peer": "Z"})
        for t in range(edge + 1, edge + 54):
            trace.ticks[t]["sda"] = released
        self.assertEqual(judge(c, trace, dut.host), 54)
        trace.ticks[edge + 54]["sda"] = released
        with self.assertRaisesRegex(Violation, "i2c-ack"):
            judge(c, trace, dut.host)
        trace.ticks.pop()
        with self.assertRaisesRegex(Violation, "capture"):
            judge(c, trace, dut.host)

    def test_uart_codebook(self):
        by_name = {c.name: c for c in cases("uart", 521, 0, 0)}
        self.assertEqual(by_name["unique"].events[0].value, 8)
        self.assertEqual(by_name["incomplete"].events[0].value, (1 << 25) - 1)
        self.assertEqual(by_name["ambiguous"].events[0].value >> 20, 19)
        for i in range(5):
            for j, fmt in enumerate(("8N1", "7E1", "7O1", "8E1", "8O1")):
                c = by_name[f"rate-{i}-{fmt}"]
                self.assertTrue(c.events[0].value & (1 << (5 * i + j)))

    def test_usb_boundaries(self):
        by_name = {c.name: c for c in cases("usb", 40, 7, 0)}
        for n in range(1, 35):
            c = by_name[f"cut-{n}"]
            self.assertEqual(c.runs[0][1], "01")
            self.assertEqual(c.runs[1][1], "10")
            # Independently count raw bit cells up to first SE0 and the gap to SOP.
            i = next(i for i, (_, v) in enumerate(c.runs) if v == "00")
            self.assertEqual(c.runs[i-1][0] - c.runs[0][0], n * 40)
            self.assertEqual(c.runs[i+1][0] - c.runs[i][0], 80)
            self.assertEqual(c.runs[i+2][1], "10")
            self.assertEqual(c.events[-2].value, 0xD2)
        # SYNC contributes the first one. First stuff is cell 14, second is 26.
        for n in (14, 26):
            c = by_name[f"cut-{n}"]
            i = next(i for i, (_, v) in enumerate(c.runs) if v == "00")
            self.assertEqual(c.runs[i-1][0] - c.runs[i-2][0], 40)
        self.assertEqual([e.kind for e in by_name["cut-16"].events], ["eop", "byte", "eop"])
        self.assertEqual(by_name["cut-17"].events[0].value, 0xFF)

    def test_usb_jitter_on_actual_crossings(self):
        for c in cases("usb", 40, 0, 30):
            if not c.name.startswith(("rate-", "jitter-", "random-")):
                continue
            i = next(i for i, (_, v) in enumerate(c.runs) if v == "00")
            edges = [t for t, _ in c.runs[:i-1]]
            def residual(width):
                return width - 40 * round(width / 40)
            for delta, limit in [(1, 5), (2, 9)]:
                errors = [residual(b-a) for a, b in zip(edges, edges[delta:])]
                self.assertTrue(all(abs(e) <= limit for e in errors))
                if c.name == "jitter-limits":
                    self.assertEqual((min(errors), max(errors)), (-limit, limit))
            skew = residual(c.runs[i-1][0] - edges[-1])
            self.assertTrue(-2 <= skew <= 6)
            if c.name in ("rate--15-jitter-0", "rate-15-jitter-0"):
                d = -15 if "--15" in c.name else 15
                elapsed = edges[-1] - edges[0]
                cells = sum(round((b-a) / 40) for a, b in zip(edges, edges[1:]))
                self.assertLessEqual(abs(elapsed - cells * 40_000 / (1000 + d)), 0.5)
