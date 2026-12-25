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

    def test_return_and_bit_budget(self):
        self.assertEqual(timing(example("xor"),8)["following_setup"],1)
        with self.assertRaises(ValueError):
            timing(example("xor"),8,1,1)
        p=example("xor",earliest_capture=12,frame=Frame(glitch_filter=True))
        with self.assertRaises(ValueError):
            timing(p,16,2,2)
        self.assertEqual(timing(p,24,2,2)["return_setup"],3)
