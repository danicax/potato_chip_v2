import unittest

from v2 import spi_modes as spi


class SPI(unittest.TestCase):
    def test_polarity_phase_and_byte_pause(self):
        for mode in range(4):
            cpol, cpha = divmod(mode, 2)
            p = spi.packet(mode, 0x53, pause=8)
            edges = [i for i, (a, b) in enumerate(zip(p.pads, p.pads[1:]), 1)
                     if (a ^ b) & 2]
            self.assertEqual(len(edges), 32)
            self.assertEqual(p.pads[0] >> 1 & 1, cpol)
            self.assertEqual(p.pads[p.release] >> 1 & 1, cpol)
            self.assertEqual(list(p.samples), edges[cpha::2])
            self.assertEqual(p.samples[8] - p.samples[7], 16)
            self.assertEqual([p.pads[t] & 1 for t in p.samples[:8]],
                             [0, 1, 0, 1, 0, 0, 1, 1])
            self.assertEqual(p.pads[0] & 1, cpha)
            for t in p.samples:
                self.assertEqual(p.pads[t-1] & 1, p.pads[t] & 1)
                self.assertEqual(p.pads[t+1] & 1, p.pads[t] & 1)

    def test_judge_rejects_bad_transfers(self):
        p = spi.packet(0, 0xa5)
        start, last = p.samples[7], p.samples[-1]
        out = ["Z"] * len(p.pads)
        out[start+3:last+2] = ["0"] * (last - start - 1)
        self.assertEqual(spi.judge(p, "".join(out)), 3)
        for tick, value, why in ((start, "0", "early drive"),
                                 (last-1, "1", "setup"),
                                 (last, "1", "wrong data"),
                                 (last+1, "1", "hold"),
                                 (last-3, "Z", "drive dropped"),
                                 (p.release+4, "0", "late release")):
            damaged = out.copy()
            damaged[tick] = value
            with self.assertRaisesRegex(ValueError, why):
                spi.judge(p, "".join(damaged))

    def test_all_modes_on_rtl(self):
        for mode in range(4):
            rows = [spi.run_mode(d, mode, 8, 0, full=False) for d in spi.DESIGNS]
            self.assertEqual(len({r["pad_sha256"] for r in rows}), 1)
            self.assertEqual([r["passed"] for r in rows], [32]*4)
            self.assertEqual([r["worst"] for r in rows], [4, 3, 6, 3])
            self.assertEqual(spi.aborts("rules", mode)["passed"], 60)

    def test_faster_clock_exposes_shift_limit(self):
        row = spi.run_mode("rules", 0, 6, 0)
        self.assertLess(row["passed"], row["total"])
        self.assertIn("setup", row["failures"])
        self.assertIn("blocked", spi.run_mode("firmware4", 1, 6, 0))
