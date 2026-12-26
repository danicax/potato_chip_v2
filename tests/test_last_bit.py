"""Check the paired workload, readback oracle and bench capture parser."""
from unittest import TestCase

from experiments import registered_oe as oe
from fpga.decode import unpack
from v2 import last_bit as lb, position


class LastBit(TestCase):
    def test_paired_frames(self):
        cases = list(lb.cases())
        self.assertEqual(len(set(cases)),512)
        for before,prefix,end,phase in cases:
            delta = prefix*2 if prefix<32 else prefix*2-128
            self.assertEqual((before+delta)&255,end)
            self.assertNotEqual(end>>7,((end+1)&255)>>7)
        result,_,_ = lb.run()
        self.assertEqual(result,oe.read(lb.RECORD)["full"])

    def test_bad_first_bit_and_dropped_state(self):
        wires = lb.pair(lb.profile(),127,0,127,0)
        raw = bytearray(b"".join(position.simulate(w) for w in wires))
        lb.grade(wires,raw)
        for t in wires[1].transactions[-2:]:
            # Mistake on the paired command or only on the later zero read.
            broken = raw[:]
            for i in (t.start+3,t.captures[0]):
                broken[len(wires[0].stream)+3*i] ^= 32
            with self.assertRaisesRegex(ValueError,"wrong bit"):
                lb.grade(wires,broken)
        with self.assertRaises(ValueError):
            lb.grade(wires,raw[:-3])

    def test_scope_enable_bits(self):
        for value in range(256):
            capture = 0x2aaa8 | sum(((value>>k)&1)<<(16-2*k) for k in range(8))
            self.assertEqual(unpack(capture),value)
            for bit in range(1,32,2):
                with self.assertRaises(ValueError):
                    unpack(capture^(1<<bit))
