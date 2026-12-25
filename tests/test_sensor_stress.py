from unittest import TestCase
from experiments import sensor as s


class SensorNoise(TestCase):
    def test_corpus_and_control(self):
        cases = list(s.corpus())
        self.assertEqual(len(cases), 20)
        self.assertEqual(sum(c.profile == "sensor/401/0" for c in cases), 7)
        case = next(c for c in cases if c.name == "live-sequence")
        peer = s.encode(case)
        self.assertEqual(len(peer), case.clocks)
        self.assertEqual(set(peer), {0, 1, 2, 3})
        for pin in case.pins:
            raw = s.inject(peer, pin, 410, 4)
            self.assertEqual([i for i, (a, b) in enumerate(zip(peer, raw)) if a != b], list(range(410, 414)))
            self.assertEqual(bytes(b & 3 for b in raw), peer)

    def test_digital_filter_and_judge(self):
        case = next(c for c in s.corpus() if c.name == "live-sequence")
        peer = s.encode(case)
        image = s.n.image(case.pins, s.program(case.profile))
        active = image[:5] + bytes([image[5] | 128]) + image[6:]
        exe = s.build()
        signals = [peer] + [s.inject(peer, "scl", 450, width) for width in range(1, 5)]
        bypass = list(s.n.replay(exe, image, signals, 1))
        direct = list(s.n.replay(s.n.build(), image, signals, 1))
        self.assertEqual(bypass, direct)
        enabled = list(s.n.replay(exe, active, signals, 1))
        self.assertEqual(s.judge(case, direct[0]), (None, 28))
        for capture in enabled[:4]:
            self.assertEqual(s.judge(case, capture), (None, 25))
        self.assertIsNotNone(s.judge(case, direct[1])[0])
        self.assertIsNotNone(s.judge(case, enabled[4])[0])
        wire, reads, status = enabled[0]
        self.assertEqual(s.judge(case, (wire, reads, b"\x04"+status[1:]))[0], "lost")
        with self.assertRaises(ValueError):
            s.judge(case, (wire[:-1], reads, status))

    def test_guard_covers_original_scl_counterexample(self):
        from experiments.start_guard import image
        case = next(c for c in s.corpus() if c.name == "id-temp-120--640")
        peer = s.inject(s.encode(case), "scl", 2358, 1)
        exe = s.build()
        original, guarded = image(case, 0), image(case)
        self.assertEqual(len(original), len(guarded))
        self.assertEqual(sum(a != b for a,b in zip(original, guarded)), 1)
        for img, result in ((original, "drive-count"), (guarded, None)):
            capture = next(s.n.replay(exe, img, [peer], 1))
            self.assertEqual(s.judge(case, capture)[0], result)
