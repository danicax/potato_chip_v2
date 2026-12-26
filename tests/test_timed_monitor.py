"""Audit the frozen reports and exercise small adversarial cases in the regular suite."""
from copy import deepcopy
from dataclasses import replace
from unittest import TestCase

from experiments import registered_oe as oe
from physical import annotate, timed_gls, position_gls
from v2 import demo, position, usb_eval, usb_monitor
from evals import usb_wire
from v2.bench import Wire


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

    def test_position_ownership_and_interrupted_reply(self):
        w,cut = position.interruptions()
        actual = position.simulate(w)
        position.judge(w,actual,True)
        first = w.transactions[0]
        extended = w.transactions[12]
        partial = w.transactions[-2]
        self.assertEqual(len(partial.captures),3)
        # A pulse on UIO5 during boot, a request, excess clocks or the first
        # aborted command used to escape the per-frame capture check.
        for edge in (2, first.start-48, first.end+1, extended.end+16, cut-8,
                     partial.captures[-1]+7, partial.end, w.t-1):
            with self.subTest(edge=edge):
                bad = bytearray(actual)
                bad[3*edge+1] ^= 32
                with self.assertRaisesRegex(ValueError,"ownership"):
                    position.judge(w,bad,True)
        # Catch a wrong partial response even if the next full query succeeds.
        for edge in partial.captures:
            bad = bytearray(actual)
            bad[3*edge] ^= 32
            with self.assertRaisesRegex(ValueError,"wrong bit"):
                position.judge(w,bad,True)
        # A spurious commit without a second reply must fail the zero read.
        bad = bytearray(actual)
        readback = w.transactions[13].captures[0]
        bad[3*readback] ^= 32
        with self.assertRaisesRegex(ValueError,"wrong bit"):
            position.judge(w,bad,True)

    def test_each_cut_sets_its_own_abort_flag(self):
        # A sticky fault from one abort can mask the absence of a later one.
        for side,limit in (("request",7),("reply",8)):
            for k in range(1,limit):
                with self.subTest(side=side,bits=k):
                    w = Wire(position.profile(False))
                    w.send(1,1,4)
                    t = w.transactions.pop()
                    edge = t.start-8*(7-k) if side=="request" else t.captures[k-1]
                    del w.stream[3*(edge+4):]
                    w.tick(n=16)
                    end = w.t-1
                    if side=="reply":
                        w.transactions.append(replace(t,captures=t.captures[:k],end=end))
                    w.send(0,int(side=="reply"),4)
                    raw = position.simulate(w)
                    self.assertEqual(raw[3*edge+2],3)
                    self.assertEqual(raw[3*end+2],0x43)
                    position.judge(w,raw,True)

    def test_replies_launched_inside_usb_packets(self):
        # Convert the monitor timestamps back to external edges by removing
        # the two sampling clocks. Exclude SE0, interpacket gaps and tail.
        capture = position.monitor_cases()
        self.assertLess(len(capture.pins),65536)
        active = bytearray(len(capture.pins))
        for start,stop,*_ in capture.expected:
            active[start-2:stop-2] = bytes([1])*(stop-start)
        total = overlap = 0
        for phase in range(32):
            w,raw,_,_ = position.trial(phase)
            enables = raw[1::3]
            launches = [i-w.boot for i in range(w.boot,w.t) if enables[i] and not enables[i-1]]
            self.assertEqual(len(launches),192)
            total += len(launches)
            overlap += sum(active[i] for i in launches if i < len(active))
        self.assertEqual((total,overlap),(6144,5027))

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
