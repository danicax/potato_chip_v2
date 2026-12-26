"""Audit the frozen reports and exercise small adversarial cases in the regular suite."""
from copy import deepcopy
from unittest import TestCase

from experiments import registered_oe as oe
from physical import annotate, timed_gls, position_gls
from v2 import demo, position, usb_eval, usb_monitor
from evals import usb_wire


class Monitor(TestCase):
    def test_independent_packet_oracle_and_receiver_faults(self):
        usb_wire.selftest()
        saved = oe.read(usb_eval.RECORD)
        usb_eval.validate(saved)
        for fn in (usb_eval.glitch, usb_eval.faults, usb_eval.overlaps):
            self.assertEqual(fn().simulate(), saved[fn.__name__])

    def test_bad_record_does_not_turn_into_a_packet(self):
        with self.assertRaisesRegex(ValueError,"truncated"):
            list(usb_eval.host_records(bytes([0,0x10,0,1,0])))
        with self.assertRaisesRegex(ValueError,"incomplete"):
            list(usb_monitor.decode([(2,1,0,4,(2,))]))
        with self.assertRaisesRegex(ValueError,"missing start"):
            list(usb_monitor.decode([(1,0,0,6,(0x80,))]))
        with self.assertRaisesRegex(ValueError,"CRC16"):
            usb_monitor.packet([0x80,0xc3,1,0])
        self.assertEqual(usb_monitor.packet([0x80,0xc3,0,0]), ("DATA0",b""))

    def test_after_freeze(self):
        saved = oe.read(position.RECORD)
        position.validate(saved)
        self.assertEqual(position.frozen_cases(), saved["cases"])
        self.assertEqual(position.controls(), saved["controls"])
        self.assertEqual(position.together(11), saved["together"][11])
        bad = deepcopy(saved)
        bad["together"][1] = bad["together"][0]
        with self.assertRaises(ValueError):
            position.validate(bad)

    def test_timing_display(self):
        self.assertEqual(demo.render(83,4).count("miss"),2)
        self.assertEqual(demo.render(83,8).count("pass"),3)
        with self.assertRaises(ValueError):
            demo.render(2,4)
        self.assertIn("0xFF",demo.move([63,63,63,63,5,-2,0]))
        with self.assertRaises(ValueError):
            demo.move([64])


class Timed(TestCase):
    def test_annotation_triplets(self):
        self.assertEqual(annotate.delay("(0.001:0.002:0.003) (0.004:0.005:0.006))",2),(3,6))
        self.assertEqual(annotate.delay("(0.001:0.002:0.003))",1),(2,2))
        for item in ("-0.003:-0.002:-0.001","3e-3:4e-3:5e-3","0.121::0.124","1:2:3"):
            for expr in (f"({item}) (0.010:0.020:0.030))", f"(0.010:0.020:0.030) ({item}))"):
                with self.assertRaises(ValueError):
                    annotate.delay(expr,1)

    def test_intersample_enable_negative_control(self):
        # End samples agree. Only the event stream reveals a short pulse.
        s = bytes([0x77,4,3]*5)
        ref = bytes([0,0,3]*3+[0,8,3]*2)
        samples = ["00000000 00000000 00000011"]*3+["00000000 00001000 00000011"]*2
        good = ["2 1250 00000000 00001000"]
        times = {"uio_oe[3]":[1250,1300]}
        timed_gls.grade(s,ref,samples,good,times)
        for bad in ([], ["2 0 00000000 00001000"],
                    good+["2 1390 00000000 00000000","2 1440 00000000 00001000"]):
            with self.assertRaises(ValueError):
                timed_gls.grade(s,ref,samples,bad,times)

    def test_timing_scope(self):
        r = oe.read(timed_gls.RECORD)
        timed_gls.validate(r)
        position_gls.validate(oe.read(position_gls.RECORD))
        for key,value in (("cells",120),("interconnect",0),("sdf_sha256","stale"),("events",0)):
            changed = deepcopy(r)
            changed["runs"][1][key] = value
            with self.assertRaises(ValueError):
                timed_gls.validate(changed)
