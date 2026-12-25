import unittest

from handoff import simulate
from oracle import oracle
from vectors import example, hypotheses


def collision():
    # At t84, 8N1 sees a bad stop at the exact instant 7N1 sees the next
    # start. The population goes 17 -> 16. At t88 the short strand dies
    # on an edge tied with its sample. Fifteen slow candidates remain.
    return dict(clock_hz=800, end_cycle=200, edges=[[0, 1], [8, 0], [16, 1], [84, 0], [88, 1]],
                hyps=[dict(id="fast-7N1", baud=100, data=7, parity="N", stop=1),
                      dict(id="fast-8N1", baud=100, data=8, parity="N", stop=1)] +
                     hypotheses((1, 2, 3)))


class Handoff(unittest.TestCase):
    def test_threshold_collision(self):
        case = collision()
        for stall in (1, 4, 9):
            for period in (1, 2, 5):
                actual, stats = simulate(case, startup=stall, period=period)
                self.assertEqual(oracle(case), actual)
                self.assertEqual(stats, dict(admitted=84, committed=84+stall+15*period, reserved=16))
        with self.assertRaisesRegex(ValueError, "state differs"):
            simulate(case, forward=False)

    def test_all_request_offsets(self):
        case = dict(example(0), clock_hz=8, end_cycle=200,
                    edges=[[0, 1], [8, 0], [16, 1], [88, 0], [96, 1], [104, 0], [160, 1]],
                    hyps=hypotheses((1,)))
        expected = oracle(case)
        for delay in (1, 4, 17):
            for request in range(8, 88):
                actual, stats = simulate(case, request=request, startup=delay, period=3)
                self.assertEqual(actual, expected)
                self.assertIsNotNone(stats["committed"])

    def test_no_capacity_and_incomplete_copy(self):
        for end in (83, 90):
            case = collision()
            case.update(end_cycle=end, edges=[row for row in case["edges"] if row[0] <= end])
            actual, stats = simulate(case)
            self.assertEqual(actual, oracle(case))
            self.assertIsNone(stats["committed"])
            self.assertEqual(stats["admitted"], None if end == 83 else 84)
