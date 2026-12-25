from copy import deepcopy
from unittest import TestCase

from experiments import registered
from formal import integrated
from physical import loads, release
from v2.report import read


class TestRelease(TestCase):
    def test_formal_models_match_real_chips(self):
        data = read("integrated")
        integrated.validate(data)
        self.assertEqual(data["runs"]["routed_rtl"]["rtl_sha256"], read("route")["repaired"]["variant"]["rtl_sha256"])
        self.assertEqual(data["runs"]["registered_rtl"]["rtl_sha256"], read("registered")["rtl_sha256"])
        for field in ("rtl_sha256", "stuck_enable_rejected", "induction_proved", "induction_length"):
            broken = deepcopy(data)
            broken["runs"]["registered_rtl"][field] = False
            with self.subTest(field=field), self.assertRaises(ValueError):
                integrated.validate(broken)

    def test_release_scope(self):
        report = read("release")
        release.validate(report)
        stream, cases = release.vectors()
        self.assertEqual(len(stream), 3 * 29736)
        self.assertEqual(len({(r["mode"], r["bit"], r["pin"], r["lsb"]) for r in cases}), 112)
        self.assertEqual(report["summary"]["failed"], 168)
        self.assertEqual(report["summary"]["affected_pins"], [1, 3, 5, 6])
        self.assertEqual(report["summary"]["peak_width_ps"], 965)
        for variant in ("column", "drive", "normal", "low", "summary"):
            d = deepcopy(report)
            r = d["rows"][0]
            if variant == "column":
                r["column"] = "max"
            if variant == "drive":
                r["pulses"][0][-1] = r["disable_ps"][r["pulses"][0][0]]
            if variant == "normal":
                r["pulses"][0][0] = 11
            if variant == "low":
                r["pulses"][0][0] = 0
            if variant == "summary":
                d["summary"]["failed"] = 0
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                release.validate(d)

    def test_event_checker_requires_drive(self):
        case = [dict(pin=1, bit=1)]
        events = [(4039, 0, 2), (4960, 2, 2), (6696, 2, 0)]
        self.assertEqual(release.summarize(case, [events])["pulses"], [[0, 4039, 4960]])
        for bad in ([], events[:-1], events[::-1], [(100, 2, 0)], [(5039, 0, 0), *events[1:]]):
            with self.assertRaises(ValueError):
                release.summarize(case, [bad])

    def test_output_registers_are_physical_drivers(self):
        ports = {"clk": {"bits": [9]}, "uio_out": {"bits": list(range(7)) + ["0"]}}
        cells = {i: {"type": "sg13cmos5l_dfrbpq_1", "connections": {"CLK": [9], "Q": [i], "RESET_B": ["1"]}}
                 for i in range(7)}
        net = dict(ports=ports, cells=cells)
        self.assertEqual(registered.direct_q(net), list(range(7)))
        for key in ("CLK", "Q", "RESET_B"):
            changed = deepcopy(net)
            changed["cells"][4]["connections"][key] = [0]
            with self.subTest(key=key), self.assertRaises(ValueError):
                registered.direct_q(changed)
        cells[4]["type"] = "sg13cmos5l_mux2_1"
        with self.assertRaises(ValueError):
            registered.direct_q(net)

    def test_cannot_claim_layout_for_registered_trial(self):
        d = read("registered")
        registered.validate(d)
        for key in ("stops", "proof", "routed", "pins", "gates", "timing"):
            bad = deepcopy(d)
            if key == "stops":
                bad["stops"]["cases"] -= 1
            if key == "proof":
                bad["proof"]["runs"]["reply_fault"]["result"] = "passed"
            if key == "routed":
                bad[key] = True
            if key == "pins":
                bad["direct_q"].pop()
            if key == "gates":
                bad[key]["netlist_sha256"] = "f" * 64
            if key == "timing":
                bad[key]["rows"]["registered-g3"]["corners"].popitem()
            with self.subTest(key=key), self.assertRaises(ValueError):
                registered.validate(bad)

    def test_zero_skew_margin_is_not_positive(self):
        point = dict(arrivals_ns=[[1.25, 4, .5, 1]] * 7, violations=0, setup_ns=1, hold_ns=.02)
        self.assertTrue(loads.passes(point, 249))
        self.assertFalse(loads.passes(point, 250))
        for bad in (-1, float("nan")):
            with self.assertRaises(ValueError):
                loads.passes(point, bad)
        for bad in (dict(violations=1), dict(hold_ns=0), dict(setup_ns=-.1)):
            self.assertFalse(loads.passes({**point, **bad}))

    def test_load_sweep(self):
        d = read("loads")
        loads.validate(d)
        self.assertEqual(len(d["rows"]), 45)
        for variant in ("stale", "negative", "missing", "duplicate", "nominal", "pin"):
            bad = deepcopy(d)
            if variant == "stale":
                bad["spef_sha256"] = "0" * 64
            if variant == "negative":
                bad["rows"][0]["violations"] = -1
            if variant == "missing":
                bad["rows"].pop()
            if variant == "duplicate":
                bad["rows"][1] = bad["rows"][0]
            if variant == "nominal":
                bad["rows"][4]["arrivals_ns"][0][0] += .1
            if variant == "pin":
                bad["rows"][0]["arrivals_ns"].pop()
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                loads.validate(bad)
