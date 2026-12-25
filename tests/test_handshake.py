"""A delayed ACK must never be counted against the following request."""
import unittest

from v2 import handshake as h


class Handshake(unittest.TestCase):
    def test_judge_controls(self):
        # Supply pin samples to a peer that chooses the next request only
        # after observing ACK. Zero means the responder is not pulling low.
        def replay(samples, **delays):
            observed = []
            def tick(req):
                observed.append(req)
                return bool(samples[len(observed) - 1])
            times = h.transfer(tick, **delays)
            return times, observed
        self.assertEqual(replay([0]*3 + [1]*4 + [0]), ((3, 3), [True]*4 + [False]*4))
        for error, samples, delays in (
            ("missing_ack", [0]*16, {}),
            ("premature_ack", [0, 1], {}),
            ("missing_release", [0]*3+[1]*17, {}),
            ("premature_release", [0]*3+[1, 0], {}),
            ("release_without_withdrawal", [0]*3+[1, 0], {"hold": 2}),
            ("unsolicited_ack", [0]*3+[1]*4+[0, 1], {"idle": 2}),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(h.Violation, error):
                replay(samples, **delays)
        for out, enable in ((8, 8), (0, 4), (0, 12)):
            with self.assertRaises(ValueError):
                h.decode(out, enable)
        with self.assertRaises(ValueError):
            replay([], hold=0)

    def test_closed_loop_and_skew(self):
        for name, expected in (("s13", 4), ("extended", 3), ("filtered", 5)):
            with self.subTest(name=name), h.peer(name) as p:
                trial = h.trial(p, count=17)
                self.assertIsNone(trial["wire_failure"])
                self.assertEqual((trial["worst_assert"], trial["worst_release"]), (expected, expected))
                self.assertEqual(trial["period_clocks"], 2 * expected + 2)
                self.assertEqual(trial["serial_abort"], name != "s13")
                skew = h.trial(p, rise=1)
                self.assertEqual(skew["wire_failure"], "missing_ack" if name == "extended" else None)
                self.assertEqual(h.withdrawn(p, 1)["after_withdrawal"], name != "filtered")
                self.assertEqual(len(h.reset_cases(p)), 4)

    def test_timeout_edges(self):
        for name, last in (("extended", 252), ("filtered", 250)):
            with self.subTest(name=name), h.peer(name) as p:
                self.assertIsNone(h.trial(p, hold=last)["wire_failure"])
                after = h.trial(p, hold=last+1)
                self.assertTrue(after["status"] & 32)
                self.assertIsNotNone(after["wire_failure"])
                self.assertNotIn("rate_hz", after)
