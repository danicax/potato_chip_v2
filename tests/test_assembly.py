import unittest
from v2.assembly import compile_assembly
from v2.bench import Wire
from v2.builder import Frame, Rules, Action
from v2.sim import ROOT


class Assembly(unittest.TestCase):
    def test_bad_handlers(self):
        for source in ("again: rx.xor A 7\ngoto again","rx.add A 1","tx.add A 1",
                       "rx.xor A 1\nrx.or B A\ntx.or A 0","replyld S 15",
                       "reply.and S 1\ntx.add A 0","rxif A 1 absent"):
            with self.assertRaises(ValueError):
                compile_assembly(source,frame=Frame(),earliest_capture=24)

    def test_multi_instruction(self):
        source=(ROOT/"examples/handler.asm").read_text()
        for k in (1,2,4):
            with self.assertRaises(ValueError):
                compile_assembly(source,frame=Frame(),lanes=k,earliest_capture=4)
            w=Wire(compile_assembly(source,frame=Frame(),lanes=k,earliest_capture=24))
            for i,(x,y) in enumerate(((0x82,2),(0x05,59),(0x84,6),(0x33,5),(0x80,6))):
                w.send(x,y,24,i%k)
            w.judge(*w.run())

    def test_table_and_rules(self):
        for k in (1,2,4):
            for code in ("rxld A 15\ntx.add A 0","replyld B 15"):
                p=compile_assembly(code,frame=Frame(),lanes=k,earliest_capture=18,
                    rules=Rules(route=(128,0),matched=Action(xor=127)),table=list(range(16)))
                w=Wire(p)
                for i in range(16):
                    w.send(i+128,i,18,i%k)
                    w.send(i,i^127,18,i%k)
                w.judge(*w.run())

    def test_predicate(self):
        source="rx.xor A 0\nif A & 8 yes\ntx.add A 3\nyes: tx.xor A 7"
        w=Wire(compile_assembly(source,frame=Frame(),earliest_capture=12))
        for i in range(16):
            w.send(i,i^7 if i&8 else i+3,12)
        w.judge(*w.run())
