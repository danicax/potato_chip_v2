"""Offline checks for the published draw. Full decoder replay is make blind."""
from hashlib import sha256
import json
from unittest import TestCase

from blind.cases import cases
from blind.draw import HERE, draw
from blind.fetch_decoders import hashes
from blind.judge import crc


class PublicDraw(TestCase):
    def test_fixed_pool_beacon_and_draw(self):
        self.assertEqual(sha256((HERE/"pool.txt").read_bytes()).hexdigest(),
                         "18a95349af4661f6d891b40efa62e04b1a155ff8de81832f0ab057ecc220d517")
        beacon = json.loads((HERE/"beacon.json").read_text())
        chosen = draw(beacon)
        self.assertEqual(chosen,json.loads((HERE/"draw.json").read_text()))
        self.assertEqual(chosen["randomness"],
                         "76107cf0745a12f9d0ebcede3e0f7dea2aa46220de6389d6ea50d60e2c111d62")
        with self.assertRaises(ValueError):
            draw(dict(beacon,round=beacon["round"]+1))
        with self.assertRaises(ValueError):
            draw(dict(beacon,signature=beacon["signature"][:-2]))

    def test_no_omissions_or_image_substitutions(self):
        tasks = json.loads((HERE/"draw.json").read_text())["tasks"]
        report = json.loads((HERE/"results.json").read_text())
        self.assertEqual([t["decoder"] for t in tasks],[r["decoder"] for r in report["tasks"]])
        self.assertEqual(len(tasks),6)
        for t,row in zip(tasks,report["tasks"]):
            self.assertIn(t["decoder"]+"/pd.py",hashes())
            group = list(cases(t))
            self.assertEqual(len(row["messages"]),len(group))
            self.assertEqual(b"".join(c.payload for c in group).hex(),t["payload"])
            for c,m in zip(group,row["messages"]):
                self.assertEqual(sha256(c.image()).hexdigest(),m["image_sha256"])
                self.assertEqual(c.payload.hex(),m["input"])
        self.assertEqual(crc(b"123456789"),0x4b)

    def test_sensor_isolates_sda_but_checks_all_output_enables(self):
        from dataclasses import replace
        from blind.judge import response
        from blind.rig import simulate
        t = next(t for t in json.loads((HERE/"draw.json").read_text())["tasks"]
                 if t["decoder"]=="am230x")
        c = next(cases(t))
        noisy = replace(c,inputs=bytes(x|0x7e for x in c.inputs))
        raw = simulate(c.image(),noisy.inputs)
        self.assertEqual(response(noisy,*raw),response(c,*raw))
        out,oe,records = raw
        wrong = bytearray(oe)
        wrong[0] |= 0x40
        with self.assertRaises(ValueError):
            response(noisy,out,wrong,records)
