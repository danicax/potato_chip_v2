"""Fault injection against saved full-system traces. No CAD installation required."""
import unittest
from . import bench, coherence, evidence
from .build import NAMES


def flip(trace, when, column):
    changed = trace.copy()
    line = trace[when]
    changed[when] = line[:column]+str(1-int(line[column]))+line[column+1:]
    return changed


class Latency(unittest.TestCase):
    def test_bad_pin_and_protocol_traces(self):
        # Mutations cover an early drive, corrupted first and last sampled bit,
        # missing handshake, status, explicit timeout flag, and missing data.
        for name in NAMES:
            _, frames, boots, total = bench.sample(name,'smoke')
            trace = evidence.unpack(name+'-smoke').decode().splitlines()
            bench.check(trace,frames,boots,total)
            frame = next(f for f in frames if f.gap==32)
            t = frame.last
            bad = [(t,8),(t+32,9),(t+32+56,9),(t+2,7),(t+2,5),(t,0),(t+1,1)]
            for when,col in bad:
                with self.subTest(name=name, when=when, col=col):
                    with self.assertRaises(ValueError):
                        bench.check(flip(trace,when,col),frames,boots,total)
            with self.assertRaises(ValueError):
                bench.check(trace[:-1],frames,boots,total)
            missed = next((i for i,r in enumerate(trace) if r[1]=='1'),None)
            if missed is not None:
                with self.assertRaises(ValueError):
                    bench.check(flip(trace,missed,1),frames,boots,total)

    def test_write_boundary(self):
        for mirror,key in [(True,'through'),(False,'snapshot')]:
            _,frames,boots,total,cases,aborts = coherence.vectors(mirror)
            trace=evidence.unpack(key).decode().splitlines()
            coherence.check_events(trace,frames,boots,total,aborts)
            self.assertEqual([v for name,i,v in cases if name=='between'],
                             [coherence.NEW if mirror else coherence.OLD]*17)
            self.assertEqual([v for name,i,v in cases if name=='snapshot'],
                             [coherence.OLD]*9+[coherence.NEW]*8)
            first = next(i for i,c in enumerate(cases) if c[:2]==('snapshot',1))
            frames[3*first].expected=coherence.OLD
            with self.assertRaises(ValueError):
                bench.check(trace,frames[:3*first+1],boots,total)

    def test_late_response_is_quiet(self):
        _,frames,boots,total = bench.sample('fused','smoke')
        trace = evidence.unpack('fused-smoke').decode().splitlines()
        i = next(i for i,r in enumerate(trace) if r[1]=='1')
        with self.assertRaises(ValueError):
            bench.check(flip(trace,i+1,8),frames,boots,total)

    def test_architecture_comparison(self):
        doc = evidence.read(evidence.SAVED/'comparison.json')
        self.assertEqual(set(doc),set(NAMES))
        self.assertEqual(sum(r['transactions'] for r in doc.values()),20240)
        self.assertEqual(doc['mirror']['worst_by_lanes']['4'],dict.fromkeys(bench.JOBS,3))
        self.assertEqual(doc['mirror']['mixed_4_lanes'], {'True':3, 'False':10})
        self.assertEqual(doc['fused']['on_time_4_lanes']['8'],[28,40])
        self.assertEqual(doc['both']['on_time_4_lanes']['8'],[2,40])
        self.assertEqual(doc['mirror']['on_time_4_lanes']['4'],[40,40])

    def test_tight_deadline(self):
        doc = evidence.read(evidence.SAVED/'comparison.json')
        for name,want in [('both',0),('fused',768),('mirror',5120)]:
            outcomes = doc[name]['tight']
            self.assertEqual(sum(outcomes[j][0] for j in bench.JOBS),want)
            self.assertTrue(all(outcomes[j][1]==1024 for j in bench.JOBS))
        self.assertEqual(doc['mirror']['tight']['mixed'],[512,1024])

    def test_stale_timing(self):
        data=evidence.read(evidence.SAVED/'runs.json')
        data['repaired']['combo']['mapped']='0'*64
        with self.assertRaises(ValueError):
            evidence.parse(evidence.unpack('fixed.log').decode(),data['repaired'])


if __name__ == '__main__':
    unittest.main()
