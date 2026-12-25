from unittest import TestCase
from unittest.mock import patch

from experiments import events
from v2 import handshake, report, spi_modes


class EventExperiment(TestCase):
    def test_independent_selectors(self):
        image = handshake.image("extended")
        held = events.enable(image, 103)
        self.assertEqual(held[21], image[21] | 128)
        self.assertEqual(held[24], 0)
        self.assertNotEqual(image[24], 0)
        image = spi_modes.program("rules", 0, 6)
        early = events.enable(image, 104)
        self.assertEqual(early[22], image[22] | 1)
        self.assertEqual(early[24], image[24])
        for code, bit in ((image, 105), (b"", 103)):
            with self.assertRaises(ValueError):
                events.enable(code, bit)

    def test_repeated_mode_or_failed_bit_rejects_report(self):
        net = next(x for x in report.read("physical")["rows"]
                   if x["groups"] == 3 and x["architecture"] == "extended")
        real_read = report.read
        for duplicate in (True, False):
            bad = real_read("events")
            if duplicate:
                bad["spi"][-1] = bad["spi"][0]
            else:
                bad["spi"][-1]["passed"] -= 1
            with patch.object(report, "read", lambda name: bad if name == "events" else real_read(name)):
                with self.assertRaisesRegex(ValueError, "event SPI coverage"):
                    report.protocol_checks(net)
