import unittest

from chip import cosim
from v2 import baseline


class Baseline(unittest.TestCase):
    def test_peer_timing(self):
        for width, value in ((1, 0), (1, 1), (8, 0xa5)):
            for gap in baseline.GAPS:
                pads, start, captures = baseline.stimulus(width, value, gap)
                self.assertEqual(captures, [start + gap + 8*i for i in range(width)])
                rises = [i for i in range(1, len(pads)) if pads[i][1] and not pads[i-1][1]]
                self.assertEqual(rises, [20+8*i for i in range(width)] + captures)
                self.assertEqual([pads[t][0] for t in rises[:width]],
                                 [int(b) for b in f"{value:0{width}b}"])
                self.assertTrue(all(p[2] == 0 for p in pads[16:-12]))
                self.assertTrue(all(p[2] == 1 for p in pads[-12:]))

    def test_matched_v2(self):
        for job, value in (("strobe", 0), ("strobe", 1), ("xor", 0x53), ("xor", 0xd3)):
            with self.subTest(job=job, value=value):
                result = baseline.measure_v2(job, value, 4)
                self.assertIsNone(result["fail"])
                self.assertEqual((result["first_drive"], result["first_correct"]), (3, 3))

    def test_matched_s13(self):
        exe = cosim.build()
        for job, value, delay in (("xor_early", 0xd3, 4), ("xor", 0x53, 6),
                                  ("strobe", 0, 6), ("strobe", 1, 6),
                                  ("strobe_early", 0, 4), ("strobe_early", 1, 4)):
            for gap in (4, 6, 8):
                with self.subTest(job=job, value=value, gap=gap):
                    r = baseline.measure(exe, job, value, gap)
                    self.assertEqual((r["first_drive"], r["first_correct"]), (delay, delay))
                    self.assertEqual(r["fail"] is None, gap > delay)
                    if gap > delay:
                        self.assertEqual(r["output_changes"][-1][1], "Z")


if __name__ == "__main__":
    unittest.main()
