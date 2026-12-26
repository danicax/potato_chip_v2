from copy import deepcopy
from unittest import TestCase

from evals.judges import Violation
from v2 import sensor_alarms as sensor
from v2.report import read


class TestSensorAlarms(TestCase):
    def test_frozen_contract_and_reloads(self):
        payload, trials, probes = sensor.vectors()
        result = read("sensor-alarms")
        self.assertEqual(sensor.sha256(payload).hexdigest(), result["controller"])
        self.assertEqual(len(trials), 56)
        self.assertEqual(len(probes), 168)
        self.assertEqual(len(payload), 6*result["clocks"])
        self.assertEqual(sum(not int(word, 16) & 65536 for word in payload.splitlines()), 3)
        for flags, bit, start, case, base in trials:
            self.assertEqual(base.stimulus(), case.stimulus())
            self.assertEqual(sensor.accepts(base, case.fixture()), flags == 0)
            self.assertEqual([f for f in range(8) if sensor.accepts(sensor.reference(bit, f), case.fixture())],
                             [flags])

    def test_independent_decoder_and_hidden_drive_controls(self):
        # Reconstruct only a judge fixture, separately from the two live runs.
        case = sensor.reference(1, 5)
        samples = []
        target, peer = "Z", "Z"
        events = dict(case.fixture().drives["sda"])
        changes = dict(case.inputs["sda"])
        for t in range(case.clocks):
            target, peer = events.get(t, target), changes.get(t, peer)
            samples.append("1 0 -" if target == "0" else ("0 0 -" if peer == "0" else "0 1 -"))
        trace, word, margin = sensor.observe(case, samples)
        self.assertEqual(word, 0xa191)
        self.assertGreater(margin, 0)
        self.assertFalse(sensor.accepts(sensor.reference(1, 4), trace))
        rises = [t for t, v in case.inputs["scl"] if v == "Z"]
        for clock, wrong in ((rises[8], "0 0 -"), (rises[8], "x 1 -"), (rises[46], "0 1 -"),
                             (samples.index("0 0 -"), "1 0 -")):
            changed = samples.copy()
            changed[clock] = wrong
            with self.subTest(clock=clock, wrong=wrong), self.assertRaises((Violation, ValueError)):
                sensor.observe(case, changed)
        with self.assertRaises(ValueError):
            sensor.observe(case, samples[:-1])

    def test_gate_evidence_does_not_rescore_originals(self):
        record = read("sensor-alarms")
        net = read("joint-final")["route"]["hashes"]["nl"]
        sensor.validate(record, net)
        self.assertEqual(sum(row["rejected"] for row in record["rows"]), 392)
        self.assertEqual(sum(r["original"] for r in record["rows"] if r["flags"] == 7), 0)
        self.assertEqual(read("oe-applications")["result"]["counts"]["ambiguous"], {"fail": 7})
        for fault in ("netlist", "samples", "wrong word", "missing bit", "rescore", "control", "old image"):
            bad = deepcopy(record)
            if fault == "netlist":
                bad["netlist"] = read("hold-final")["route"]["hashes"]["nl"]
            elif fault == "samples":
                bad["gate_samples"] = "0"*64
            elif fault == "wrong word":
                bad["rows"][0]["word"] ^= 0x2000
            elif fault == "missing bit":
                bad["rows"].pop()
            elif fault == "rescore":
                bad["rows"][0]["original"] = True
            elif fault == "control":
                bad["rows"][0]["rejected"] = 6
            elif fault == "old image":
                bad["images"][0] = bad["images"][-1]
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                sensor.validate(bad, net)
