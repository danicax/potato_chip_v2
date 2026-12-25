from copy import deepcopy
from unittest import TestCase
from physical.eco.connectivity import signature


class RepairCheck(TestCase):
    def setUp(self):
        self.orig = {"ports":{"src":{"bits":[3],"direction":"input"},"out":{"bits":[4],"direction":"output"}},
                     "cells":{"gate":{"type":"example","connections":{"A":[3],"Y":[4]}}}}
        self.new = deepcopy(self.orig)
        self.new["cells"]["gate"]["connections"]["A"] = [5]
        self.new["cells"]["eco_1"] = {"type":"sg13cmos5l_buf_4","connections":{"A":[3],"X":[5]}}
        self.new["cells"]["eco_2"] = {"type":"sg13cmos5l_dlygate4sd3_1","connections":{"A":[6],"X":[4]}}
        self.new["cells"]["gate"]["connections"]["Y"] = [6]

    def test_only_transparent_changes(self):
        a,_ = signature(self.orig)
        b,extra = signature(self.new)
        self.assertEqual(a,b)
        self.assertEqual(sum(extra.values()),2)
        for bad in ("swap","invert","loop"):
            dut=deepcopy(self.new)
            if bad=="swap":
                dut["cells"]["gate"]["connections"]["A"]=[6]
                self.assertNotEqual(a,signature(dut)[0])
            else:
                if bad=="loop":
                    dut["cells"]["eco_1"]["connections"]["A"]=[5]
                else:
                    dut["cells"]["eco_1"]["type"]="sg13cmos5l_inv_1"
                with self.assertRaises(ValueError):
                    signature(dut)
