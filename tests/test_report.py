from html.parser import HTMLParser
from unittest import TestCase
from v2.builder import Frame, example
from v2.report import render
from v2.tool import timing


class TestReport(TestCase):
    def test_tabs(self):
        tabs=[]
        panels=[]
        class Page(HTMLParser):
            def handle_starttag(self,tag,attrs):
                a=dict(attrs)
                if a.get("role")=="tab":
                    tabs.append((a["id"],a["aria-controls"]))
                if a.get("role")=="tabpanel":
                    panels.append((a["aria-labelledby"],a["id"]))
        html=render()
        Page().feed(html)
        self.assertEqual(tabs,panels)
        self.assertEqual(tabs,[("d","designs"),("e","evals")])
        self.assertNotIn("{{",html)
        self.assertIn("2,440",html)
        designs, evals = html.split('<article role="tabpanel" id="evals"')
        self.assertIn("SRAM wiring · placement trials before fill", designs)
        self.assertIn("SRAM stress · 300 ps uncertainty", evals)
        self.assertIn("Added delays on short paths", designs)
        self.assertIn("Delay trial · before fill", evals)
        self.assertIn("Checkpoint 10 · clock sweep after fill", evals)
        self.assertNotIn("clock sweep after fill", designs)
        self.assertIn("Registered G3 · 48 MHz layout", designs)
        self.assertIn("50 disconnected before repair · 0 after", evals)
        self.assertIn("18,144 simulations", evals)
        self.assertIn("18,648 exact matches", evals)
        self.assertIn("Registered G3 rebuild", evals)
        self.assertIn("29 pass counts", evals)
        self.assertIn("Only date fields differed", evals)
        self.assertIn("Four-delay rebuild", evals)
        self.assertIn("12 identical OpenSTA logs", evals)
        self.assertIn("9 identical pin traces", evals)
        self.assertIn("21 delays + buffer", designs)
        self.assertIn("Verified after fill", designs)
        self.assertIn("Four-delay layout · checks after fill", evals)
        self.assertIn("3,333 endpoints", evals)
        self.assertIn("Checkpoint 10 · timing repairs", designs)
        self.assertIn("30 cells · aligned", designs)
        self.assertIn("Six original failures", evals)
        self.assertIn("84 distinct conditions", evals)
        self.assertIn("445,331-clock run", evals)
        self.assertIn("0xE191", evals)
        self.assertIn("392 wrong expectations rejected", evals)
        self.assertNotIn("Sensor alarm bits", designs)
        self.assertNotIn("Six original failures", designs)
        self.assertNotIn("21 delays + buffer", evals)

    def test_return_and_bit_budget(self):
        self.assertEqual(timing(example("xor"),8)["following_setup"],1)
        with self.assertRaises(ValueError):
            timing(example("xor"),8,1,1)
        p=example("xor",earliest_capture=12,frame=Frame(glitch_filter=True))
        with self.assertRaises(ValueError):
            timing(p,16,2,2)
        self.assertEqual(timing(p,24,2,2)["return_setup"],3)
