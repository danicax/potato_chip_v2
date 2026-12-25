from unittest import TestCase
from physical.collect import validate
from v2.report import read


class LayoutEvidence(TestCase):
    def test_cannot_mix_layouts_or_omit_corner(self):
        for edit in ("netlist","hold","electrical","precheck","pin","repair","vector"):
            data,windows = read("route"),read("route-windows")
            r=data["repaired"]
            if edit=="netlist":
                r["hashes"]["nl"]=data["original"]["hashes"]["nl"]
            if edit=="hold":
                next(iter(r["corners"].values()))["hold_ns"]=-0.001
            if edit=="electrical":
                r["counts"]["design__max_cap_violation__count"]=1
            if edit=="precheck":
                r["prechecks"].pop()
            if edit=="pin":
                next(iter(windows["repaired"]["corners"].values()))["pins"][0]["turn_on_ns"]+=1
            if edit=="repair":
                data["connectivity"]["terminals"]-=1
            if edit=="vector":
                r["gates"]["stimulus_sha256"]="a"*64
            with self.subTest(edit=edit),self.assertRaises(ValueError):
                validate(data,windows)
