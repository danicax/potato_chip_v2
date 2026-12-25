"""Fast checks on the archived proof inputs. Rerun formal.check for fresh SAT."""
from hashlib import sha256
import json
from pathlib import Path
import unittest

from formal import check


class FormalEvidence(unittest.TestCase):
    def test_clean_and_mutant_inputs(self):
        original = check.RTL.read_text()
        with self.assertRaises(ValueError):
            check.mutate("two two", "two", "one")
        with self.assertRaises(ValueError):
            check.mutate("two", "three", "one")
        for name, (_, before, after) in check.CHECKS.items():
            with self.subTest(name=name):
                self.assertNotEqual(check.mutate(original, before, after), original)

    def test_saved_inputs_and_scope(self):
        report = json.loads((check.ROOT / "evidence/formal.json").read_text())
        self.assertTrue(report["complete"])
        self.assertEqual(report["variant"], 3)
        for field, path in (("rtl", check.RTL), ("harness", check.HARNESS), ("script", Path(check.__file__))):
            self.assertEqual(report[field + "_sha256"], sha256(path.read_bytes()).hexdigest(),
                             "stale proof, rerun python3 -m formal.check --output evidence/formal.json")
        self.assertEqual(set(report["checks"]), set(check.CHECKS))
        for name, (depth, before, after) in check.CHECKS.items():
            with self.subTest(name=name):
                self.assertEqual(report["checks"][name],
                                 dict(depth=depth, bounded=True, mutation_rejected=True,
                                      mutation=[before, after]))
