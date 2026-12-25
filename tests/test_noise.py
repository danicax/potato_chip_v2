"""Validate the two distinct spike draws against the original judge and model."""
from unittest import TestCase

from v2 import noise as n


class Noise(TestCase):
    def test_distinct_draws(self):
        for cpb, first in ((22, 0.6418170458616796), (150, 0.11557597280828669)):
            draws = list(n.draws(cpb))
            self.assertEqual(len(draws), 2496)
            self.assertEqual(draws[0], ("i2c", cpb, 0, ("scl", first, 1)))
            self.assertEqual(len({row[2] for row in draws}), 52)
        with self.assertRaises(ValueError):
            list(n.draws(100))

    def test_injection_is_receiver_only(self):
        peer = bytes(range(4)) * 8
        for pin, mask in (("scl", 4), ("sda", 8)):
            for width in range(1, 4):
                signal = n.stimulus(peer, pin, 7, width)
                self.assertEqual(bytes(x & 3 for x in signal), peer)
                self.assertEqual([i for i, b in enumerate(signal) if b & mask],
                                 list(range(7, 7 + width)))
        with self.assertRaises(ValueError):
            n.stimulus(peer, "bogus", 2, 2)
        with self.assertRaises(ValueError):
            n.decode([16, 5, 0], 100)

    def test_rtl_clean_and_spikes(self):
        exe = n.build()
        for cpb in (22, 150):
            with self.subTest(cpb=cpb):
                case = next(n.cases("i2c", cpb, 91, 4))
                img = n.image(tuple(n.WIRES), n.i2c(cpb))
                peer = n.encoded(case)
                signals = [peer] + [n.stimulus(peer, "sda", 120, width)
                                    for width in (1, 2, 3)]
                trial = list(n.replay(exe, img, signals, 1))
                line, reads, status = trial[0]
                self.assertIsNone(n.verdict(case, line, reads))
                self.assertFalse(any(x & 0x1c for x in status))
                # The old model sees the same resolved wire on each clean tick.
                for i, pin in enumerate(n.WIRES):
                    self.assertEqual([str((b >> (6 + i)) & 1) for b in line],
                                     n.spikes.clean("i2c", cpb, 0, pin))
                for data, stream, _ in trial[1:]:
                    self.assertEqual(n.verdict(case, data, stream), "i2c-start-early")
                # The pin judge must notice a wrong driver or a lost host record.
                damaged = bytearray(line)
                damaged[0] |= 4
                self.assertEqual(n.verdict(case, damaged, reads), "i2c-stretch")
                self.assertEqual(n.verdict(case, line, b""), "i2c-start")
                filtered = list(n.replay(exe, img, signals, 4))
                # The extra three clocks reject the short spike, but consume the
                # ACK margin in the unmodified 22-clock firmware, even when clean.
                for data, stream, _ in filtered:
                    self.assertEqual(n.verdict(case, data, stream),
                                     None if cpb == 150 else "i2c-ack")
