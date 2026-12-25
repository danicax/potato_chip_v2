"""Calibration, malformed wires, adversarial samples and judge mutations."""

import random
import unittest

import fork_model
import shared
from oracle import judge, oracle
from vectors import BAUDS, example, hypotheses, wire


class UART(unittest.TestCase):
    def check_all(self, case):
        expected = oracle(case)
        for backend in (fork_model, shared):
            self.assertEqual(backend.run(case), expected)
        return expected["masks"]

    def test_published_vectors(self):
        # Bit order is 8N1, 7E1, 7O1, 8E1, 8O1. Both formats with
        # seven data bits remain possible until their parity bit arrives.
        self.assertEqual(self.check_all(example(1)),
                         [[0, 31], [4443, 27], [4964, 19], [10172, 17], [10693, 1]])
        self.assertEqual(self.check_all(example(0)),
                         [[0, 31], [4443, 27], [4964, 19], [5485, 3], [9651, 1]])

    def test_independent_rearm_and_edge_tie(self):
        case = fork_model.COUNTEREXAMPLE
        self.assertEqual(oracle(case), fork_model.COUNTEREXAMPLE_EXPECTED)
        self.assertEqual(self.check_all(case), [[0, 3], [82, 1]])
        self.assertEqual(self.check_all(dict(case, end_cycle=81, edges=case["edges"][:-1])), [[0, 3]])
        self.assertEqual(self.check_all(dict(case, end_cycle=82)), [[0, 3], [82, 1]])

    def test_idle_glitch_and_all_dead(self):
        case = dict(clock_hz=8, end_cycle=12, hyps=hypotheses([1]), edges=[[0, 1]])
        self.assertEqual(self.check_all(case), [[0, 31]])
        self.assertEqual(self.check_all(dict(case, edges=[[0, 1], [8, 0], [12, 1]])),
                         [[0, 31], [12, 0]])

    def test_resource_boundary(self):
        case = wire(115200, "8N1", [0x41], [1])
        self.check_all(dict(case, hyps=case["hyps"][:16]))
        for n in (17, 20, 25):
            c = dict(case, hyps=case["hyps"][:n])
            self.assertEqual(fork_model.run(c), dict(overflow=True, trap=True, emits=[], masks=[[0, 0]]))
            self.assertEqual(shared.run(c), oracle(c))

    def test_judge_rejects_mutations(self):
        good = oracle(example(1))
        self.assertEqual(judge(good, good), "pass")
        bad = [dict(overflow=True), dict(trap=True), dict(emits=[[1, 0, 1]]),
               dict(masks=[[0, 31], [4443, 1]]), dict(masks=good["masks"][:-1]),
               dict(masks=good["masks"][:-1] + [[10694, 1]])]
        for change in bad:
            self.assertNotEqual(judge(good, dict(good, **change)), "pass")

    def test_random_edges(self):
        rng = random.Random(5726)
        for _ in range(500):
            end = rng.randrange(100, 600)
            times = sorted(rng.sample(range(1, end+1), rng.randrange(35)))
            edges = [[0, 1]] + [[t, i % 2] for i, t in enumerate(times)]
            h = hypotheses([1, 2, 3])
            h.append(dict(id="1-7N1", baud=1, data=7, parity="N", stop=1))
            self.check_all(dict(clock_hz=25, end_cycle=end, edges=edges, hyps=h))

    def test_ambiguous_even_after_repetition(self):
        case = wire(115200, "7E1", [65]*20, [0]*20, bauds=BAUDS[-1:])
        self.assertEqual(self.check_all(case)[-1][1], 3)
