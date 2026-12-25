"""Run fresh firmware checks on both versions of the V2 production wrapper."""
from copy import deepcopy
from dataclasses import replace
from itertools import product
from unittest import TestCase

from experiments import registered_oe as oe
from v2 import fast_profiles as fw, profile_eval as suite
from v2 import handshake as hs, sim, spi_modes as spi
from v2.report import read


class FastProfiles(TestCase):
    def test_spi6_requires_synchronous_clock(self):
        for arg in (dict(mode=False), dict(mode=4), dict(period=8), dict(pause=1),
                    dict(select_lead=4), dict(xor=-1), dict(xor=256)):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                fw.spi_image(**{"mode": 0, **arg})

    def test_spi6_pins_recovery_and_programmable_mask(self):
        for exe in (sim.build(), oe.rtl_exe()):
            for mode in range(4):
                suite.spi_trials(exe, mode, full=False)
                # Program a different function without changing the RTL.
                for mask in (0, 0xff, 0x4d):
                    img = fw.spi_image(mode, xor=mask)
                    packets = [spi.packet(mode, x, 6, phase=x%4) for x in range(256)]
                    (shots, status), = spi.capture("s13", mode, 6, [packets], exe=exe, img=img)
                    self.assertEqual((len(shots), status), (256, 3))
                    for packet, trace in zip(packets, shots):
                        # Independent byte decode at every actual capture.
                        byte = int("".join(trace[t] for t in packet.samples[8:]), 2)
                        self.assertEqual(byte, packet.command ^ mask)
                        # Reuse the peer setup and hold checks with its fixed A5 mask.
                        expected = replace(packet, command=packet.command ^ mask ^ 0xa5)
                        self.assertEqual(spi.judge(expected, trace), 4 - (mode & 1))

    def test_ack_withdrawal_and_hold(self):
        for rtl, filtered in product((sim.RTL, suite.registered_source()), (False, True)):
            delay = 9 if filtered else 4
            with hs.peer("s13", rtl=rtl, code=fw.ack_image(filtered), secondary=False) as peer:
                result = hs.trial(peer, count=16, hold=512)
                self.assertIsNone(result["wire_failure"])
                self.assertEqual((result["worst_assert"], result["worst_release"]), (delay, delay))
                self.assertFalse(peer.tick(ui=0x77))
                self.assertEqual(peer.status, 0)
                for width in range(1, 5):
                    row = hs.withdrawn(peer, width)
                    self.assertEqual(row["after_withdrawal"], not filtered or width >= 4)
                self.assertEqual(len(hs.reset_cases(peer)), 4)

    def test_coverage_and_negative_controls(self):
        certified = read("fast-profiles")
        suite.validate(certified)
        for reason in ("missing_cut", "missed_failure", "false_abort", "hold", "four_clocks"):
            bad = deepcopy(certified)
            for rows in bad["results"].values():
                if reason == "missing_cut":
                    rows["spi"][0]["uninterrupted_retries"] -= 1
                elif reason == "missed_failure":
                    rows["spi"][1]["paused_misses"] = 0
                elif reason == "false_abort":
                    rows["ack"][0]["serial_status"] = 64
                elif reason == "hold":
                    rows["ack"][0]["holds"].pop()
                else:
                    rows["ack"][1]["withdrawal_pulse"][-1] = False
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                suite.validate(bad)
