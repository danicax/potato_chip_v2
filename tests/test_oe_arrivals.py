from unittest import TestCase

from physical import oe_arrivals as paths, oe_waveforms as w, route_markers


class TimingCrossCheck(TestCase):
    def test_falling_data_uses_rising_clock_path(self):
        gates = {"ck": ("buf_1", "buffer", "X", {"A": "clk"})}
        # Make the falling clock path conspicuously different.
        links = {"buffer.A": ("clk", (11, 97))}
        arcs = {"buffer": [("A", "", (16, 89))]}
        for i, name in enumerate(w.OUTPUTS):
            inst = f"q{i}"
            gates[name] = ("dfrbpq_1", inst, "Q", {"CLK": "ck"})
            links[inst+".CLK"] = ("buffer.X", (13, 67))
            links[name] = (inst+".Q", (9, 10))
            arcs[inst] = [("CLK", "", (31+i*10, 47+i*10))]
        timing = paths.arrivals(gates, links, arcs)
        self.assertEqual(timing["uio_out[0]"], [80, 97])
        self.assertEqual(timing["uio_oe[0]"], [150, 167])
        cases = [dict(before_pins=[1, 0], after_pins=[0, 1]),
                 dict(before_pins=[0, 1], after_pins=[0, 0]),
                 dict(before_pins=[62, 0], after_pins=[62, 0])]
        self.assertEqual(paths.expected(cases, timing),
                         [[(97, 0, 0), (150, 0, 1)], [(167, 0, 0)], []])
        row = dict(minimum_gap_ps=53, first_disable_ps=167, last_disable_ps=227)
        paths.verify(row, timing)
        timing["uio_out[6]"][1] = 210  # Exact tie on a less frequently used pin
        with self.assertRaises(ValueError):
            paths.verify(row, timing)
        links["q1.CLK"] = ("other.X", (13, 67))
        with self.assertRaises(ValueError):
            paths.arrivals(gates, links, arcs)

    def test_marker_localization_counts_rail_shorts_and_rejects_truncation(self):
        example = ("violation type: Short\n\tsrcs: net:VPWR net:n7\n"
                   "\tbbox = (48.0000, 200.5000) - (54.0000, 201.0000) on Layer Metal3\n")
        data = route_markers.summarize(example + example.replace("VPWR", "n7"))
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["busiest_signals"], {"n7": 2})
        self.assertEqual(data["busiest_tiles"], [[50, 200, 2]])
        self.assertEqual(data["by_layer"], {"Short Metal3": 2})
        self.assertEqual(route_markers.summarize("")["total"], 0)
        for bad in (example[:-6], example.replace("54.0000", "42.0000"), "incomplete"):
            with self.assertRaises(ValueError):
                route_markers.summarize(bad)

    def test_antenna_repair_cannot_reroute_functional_terminals(self):
        from copy import deepcopy
        from physical.oe_chain import diode_delta

        old = dict(cells={"driver": dict(type="sg13cmos5l_buf_4", connections={"A": [1], "X": [2]})},
                   ports={"clk": dict(direction="input", bits=[1]),
                          "out": dict(direction="output", bits=[2])})
        sample = deepcopy(old)
        sample["cells"]["ANTENNA_1"] = dict(type="sg13cmos5l_antennanp", connections={"A": [2]})
        self.assertEqual(diode_delta(old, deepcopy(sample)), dict(nets=2, terminals=4,
                         diodes=["ANTENNA_1"], protected_nets=1))
        for fault in ("load", "extra", "floating", "wiring", "inverter"):
            new = deepcopy(sample)
            cell = new["cells"]["ANTENNA_1"]
            if fault == "load":
                cell["type"] = "sg13cmos5l_buf_1"
            elif fault == "extra":
                cell["connections"]["X"] = [3]
            elif fault == "floating":
                cell["connections"]["A"] = [3]
            elif fault == "wiring":
                new["ports"]["out"]["bits"] = [1]
            else:
                new["cells"]["driver"]["type"] = "sg13cmos5l_inv_1"
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                diode_delta(old, new)

    def test_diode_power_is_checked_before_and_after_fill(self):
        from physical.oe_chain import diode_ports

        def fixture(before):
            rows = []
            for i in range(1, 45):
                ports = ".VDD(VPWR),\n .VSS(VGND), " if i < 20 or not before else ""
                rows.append(f" sg13cmos5l_antennanp ANTENNA_{i} ({ports}.A(\\lane[{i}] ));")
            return "\n".join(rows)

        old, new = fixture(True), fixture(False)
        loads = diode_ports(old, before=True)
        self.assertEqual(diode_ports(new), loads)
        self.assertEqual(loads["ANTENNA_44"], r"\lane[44]")
        for bad in (old, new.replace("VSS(VGND)", "VSS(VPWR)", 1),
                    new.replace(".VDD(VPWR),", "", 1),
                    new.replace("ANTENNA_1 ", "ANTENNA_2 "),
                    new.replace("VDD(VPWR)", "VSS(VGND)", 1),
                    new.replace(r"\lane[20]", ""), new.replace(r"\lane[44]", "VGND"),
                    new.split("ANTENNA_44")[0]):
            with self.assertRaises(ValueError):
                diode_ports(bad)
        with self.assertRaises(ValueError):
            diode_ports(new, before=True)
