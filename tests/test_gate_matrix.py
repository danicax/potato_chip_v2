from copy import deepcopy
from unittest import TestCase

from physical.review import window_margins
from v2.gate_matrix import inputs
from v2.report import read


class Matrix(TestCase):
    def test_challenge_gate_sweep(self):
        wires = inputs()
        pairs = {(w.f.rx_bits,w.f.tx_bits) for w in wires[7:]}
        self.assertEqual(pairs, {(n,m) for n in range(1,17) for m in range(1,9)})
        self.assertTrue(all(len(w.transactions)==4 for w in wires[7:]))

    def test_extracted_window_checks(self):
        fixture = read("physical-windows")
        rows = window_margins(fixture)
        self.assertEqual(len(rows),12)
        self.assertEqual(sum(r["negative_turn_on"] for r in rows if r["domain"]=="fast_msb"),21)
        for action in ("margin", "missing", "wrong"):
            changed = deepcopy(fixture)
            corner = next(iter(changed["corners"].values()))
            if action == "margin":
                corner["pins"][1]["turn_on_ns"] += 1
            if action == "missing":
                corner["by_launch"].pop("firmware")
            if action == "wrong":
                corner["by_launch"]["fast_lsb"][1]["pin"] = 0
            with self.assertRaises(ValueError):
                window_margins(changed)
