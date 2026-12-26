"""Byte-level deadline checks against the registered checkpoint, including mutations."""
from copy import deepcopy
from dataclasses import replace
import json
from unittest import TestCase
from chip import asm
from v2 import certify, position
from v2.assembly import compile_assembly
from v2.builder import Frame, example
from v2.bench import Wire
from v2.physical import ROOT
from v2.tool import timing


class Contract(TestCase):
    def setUp(self):
        self.board = json.loads((ROOT/"examples/board.json").read_text())

    def test_registered_deadlines(self):
        # Exercise each path at each scheduler phase, including a real read.
        for lanes in (1,2,4):
            for text,table,request,answer in (
                ("reply.xor A 165",None,2,167),
                ("rx.or A 0\nif A & 1 odd\ntx.xor A 2\nodd: add A 1\ntx.add A 4",None,3,8),
                ("replyld A 15",list(range(16)),0x83,3),
                ("rxld A 15\ntx.add A 1",list(range(16)),0x83,4)):
                prog = compile_assembly(text,frame=Frame(),lanes=lanes,earliest_capture=24,table=table)
                proof = certify.certify(prog.image,10,self.board)
                wire = Wire(prog)
                for phase in range(lanes):
                    wire.send(request,answer,24,phase=phase,period=10)
                raw = position.simulate(wire)
                got = wire.judge(list(zip(raw[::3],raw[1::3])),raw[2::3])
                self.assertEqual(proof["worst_clocks"],max(got))
                self.assertEqual(proof["worst_clocks"],prog.worst_clocks)
                self.assertEqual(proof["reply_paths"],2 if "if " in text else 1)

    def test_examples(self):
        for name in ("xor","echo","state","register","lookup","mixed"):
            for lanes in (1,2,4):
                prog = example(name,lanes=lanes)
                result = certify.certify(prog.image,10,self.board)
                self.assertEqual(result["worst_clocks"],prog.worst_clocks)
                self.assertEqual(result["firmware_reachable"],name=="mixed")

    def test_byte_mutations_if_the_profile_metadata_is_stale(self):
        p = example("xor")
        # A new predicate exposes the formerly unreachable firmware path.
        raw = bytearray(p.image)
        raw[14] = 128
        damaged = replace(p,image=bytes(raw))
        self.assertEqual(timing(damaged,10)["return_setup"],1)
        with self.assertRaisesRegex(ValueError,"mailbox budget"):
            certify.certify(damaged.image,10,self.board)
        w = Wire(damaged)
        for phase in range(4):
            w.send(0x80,0x25,4,phase=phase,period=10)
        out = position.simulate(w)
        self.assertTrue(any(out[3*t.end+2]&8 for t in w.transactions))
        for data in (p.image[:-1],p.image+b"\x00",p.image+p.image):
            with self.assertRaises(ValueError):
                certify.analyze(data)

    def test_no_infinite_or_missing_reply(self):
        p = compile_assembly("rx.add A 2\ntx.xor A 1",frame=Frame(),earliest_capture=20)
        for pc,word in ((2,asm.encode("goto",(1,),1)),(2,asm.encode("wait",(0,1),1)),
                        (2,asm.encode("add",("A",4),4)),(3,asm.encode("goto",(2,),1)),
                        (2,asm.encode("goto",(200,),1)),(1,asm.encode("set",("A",1),1))):
            b = bytearray(p.image)
            b[28+4*pc:32+4*pc] = word.to_bytes(4,"little")
            with self.assertRaises(ValueError):
                certify.analyze(bytes(b))

    def test_external_deadlines(self):
        p = example("xor")
        def test(board):
            return certify.certify(p.image,10,board)["slack_ps"]
        for limit,field in (("first_setup","peer_setup"),("peer_hold","peer_hold")):
            b = deepcopy(self.board)
            b[field] += test(b)[limit]
            self.assertEqual(test(b)[limit],0)
            b[field] += 1
            with self.assertRaisesRegex(ValueError,limit):
                test(b)
        b = deepcopy(self.board)
        b["release_limit"] -= test(b)["release"]
        self.assertEqual(test(b)["release"],0)
        b["release_limit"] -= 1
        with self.assertRaisesRegex(ValueError,"release"):
            test(b)
        for key,values,error in (("clock_in",[0,60000],"clock_pulse"),
                                 ("select_in",[0,110000],"select_lead"),
                                 ("data_in",[0,110000],"input_setup"),
                                 ("enable_out",[0,30000],"first_setup")):
            with self.assertRaisesRegex(ValueError,error):
                test(dict(self.board,**{key:values}))

    def test_pullup_following_bit_and_watchdog(self):
        p = example("echo",frame=Frame(open_drain=True),earliest_capture=12)
        with self.assertRaisesRegex(ValueError,"pull-up"):
            certify.certify(p.image,10,self.board)
        with self.assertRaisesRegex(ValueError,"following_setup"):
            certify.certify(p.image,10,dict(self.board,pullup=30000))
        certify.certify(p.image,16,dict(self.board,pullup=30000))
        with self.assertRaisesRegex(ValueError,"watchdog"):
            certify.certify(example("echo").image,192,self.board)

    def test_schema(self):
        for b in (dict(self.board,skew=1),dict(self.board,data_out=[5,2]),
                  dict(self.board,jitter=-1),dict(self.board,peer_setup=1.2),
                  dict(self.board,enable_out=[0,True]),{}):
            with self.assertRaises(ValueError):
                certify.certify(example("xor").image,10,b)

    def test_verify_the_emitted_image_and_refuse_stale_attestation(self):
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as tmp:
            image = Path(tmp)/"image.bin"
            manifest = Path(tmp)/"timing.json"
            cmd = [sys.executable,"-m","v2.certify","--board",str(ROOT/"examples/board.json")]
            manifest.write_bytes(subprocess.check_output([*cmd,"xor","--output",str(image)]))
            verify = [*cmd,str(image),"--verify",str(manifest)]
            self.assertEqual(subprocess.check_output(verify),manifest.read_bytes())
            # Same deadline and paths, different image contents.
            image.write_bytes(example("state").image)
            stale = subprocess.run(verify,capture_output=True)
            self.assertNotEqual(stale.returncode,0)
            self.assertIn(b"stale timing certificate",stale.stderr)
            self.assertEqual(stale.stdout,b"")
            before = image.read_bytes()
            failed = subprocess.run([*cmd,"xor","--period","4","--output",str(image)],capture_output=True)
            self.assertNotEqual(failed.returncode,0)
            self.assertEqual(image.read_bytes(),before)

    def test_filtered_tuple_and_actual_pin(self):
        # If the clock returns to idle after select, the qualifying pair may
        # have to start again. Release must cover the slower path.
        p = example("xor",frame=Frame(glitch_filter=True),earliest_capture=8)
        b = dict(self.board,release_limit=121000)
        first = certify.certify(p.image,16,b)
        self.assertGreater(first["slack_ps"]["release"],0)
        late = dict(b,clock_in=[2500,10000])
        with self.assertRaisesRegex(ValueError,"release"):
            certify.certify(p.image,16,late)
        for pin in range(7):
            other = [x for x in range(7) if x!=pin][:3]
            raw = example("xor",frame=Frame(pins=(*other,pin))).image
            bounds = certify.certify(raw,10,self.board)
            rows = json.loads(certify.JOINT.read_text())["arrivals_ps"]
            last = max(max(r[f"uio_oe[{pin}]"]) for r in rows)
            self.assertEqual(bounds["enable_path_ps"][1],last+5000)

    def test_async_aperture_and_phase_sweep(self):
        from math import ceil
        tick = certify.TICK
        p = example("xor")
        def slack(a):
            return certify.certify(p.image,10,dict(self.board,aperture=a))
        # Previously a late capture near the sampling edge could use up
        # to another aperture on top of the arbitrary phase.
        with self.assertRaisesRegex(ValueError,"first_setup"):
            slack(4000)
        for aperture in (0,500,2984):
            proof = slack(aperture)
            b = proof["contract_ps"]
            late = b["clock_in"][1]+b["jitter"]+aperture
            capture = 4*tick-b["jitter"]-b["peer_setup"]
            # At each chosen phase sample on the next eligible internal
            # edge. Include a phase just 1/3 ps before that eligibility.
            phases = [tick*i/257 for i in range(257)]+[late-tick/62500]
            def margin(phase):
                edge = phase+ceil((late-phase)/tick)*tick
                return capture-(edge+2*tick+max(proof["data_path_ps"][1],proof["enable_path_ps"][1]))
            lowest = min(map(margin,phases))
            self.assertLessEqual(proof["slack_ps"]["first_setup"],lowest)
            self.assertLess(lowest-proof["slack_ps"]["first_setup"],1)
        with self.assertRaisesRegex(ValueError,"first_setup"):
            slack(2985)
        baseline,guarded = (slack(a)["slack_ps"] for a in (0,500))
        for name in ("first_setup","following_setup","peer_hold","release"):
            self.assertEqual(baseline[name]-guarded[name],500)
        for name in ("clock_pulse","input_setup","input_hold","select_lead","select_trail","watchdog"):
            self.assertEqual(baseline[name]-guarded[name],1000)

    def test_final_clock_select_skew_in_frozen_rtl(self):
        for filtered,expected in ((False,[0,1,2,3,3,3,3]),(True,[2,3,5,5,6,5,5])):
            p = example("xor",frame=Frame(glitch_filter=filtered),earliest_capture=8)
            releases = []
            for skew in range(-3,4):
                w = Wire(p)
                w.send(0,0xa5,8,period=16)
                t = w.transactions[0].captures[-1]+8
                # Select goes inactive at t. Return SCLK to idle at t+skew.
                for i in range(-8,16):
                    w.stream[3*(t+i)+1] = (2 if i<skew else 0) | (4 if i>=0 else 0)
                raw = position.simulate(w)
                self.assertEqual(raw[-1],3)
                releases.append(next(i for i in range(-6,16) if not raw[3*(t+i)+1]))
            self.assertEqual(releases,expected)

    def test_all_bytes_and_scheduling_phases(self):
        """End-to-end comparison with the frozen digital pins, under ideal sampling."""
        frames = 0
        for filtered in (False,True):
            frame = Frame(glitch_filter=filtered)
            period = 16 if filtered else 10
            board = dict(self.board,release_limit=135000) if filtered else self.board
            for lanes in (1,2,4):
                for name in ("xor","mixed","handler"):
                    if name=="handler":
                        p = compile_assembly((ROOT/"examples/handler.asm").read_text(),
                                             lanes=lanes,frame=frame,earliest_capture=24)
                    else:
                        p = example(name,lanes=lanes,frame=frame)
                    proof = certify.certify(p.image,period,board)
                    wire = Wire(p)
                    acc = 0
                    for phase in range(lanes):
                        for x in range(256):
                            if name=="handler":
                                if x&128:
                                    acc = (acc+(x&127))%256
                                    reply = acc
                                else:
                                    reply = ((x^0x33)+5)&255
                            elif name=="mixed" and x&128:
                                reply = ((x&15)*73+41)&255
                            else:
                                reply = x^0xa5
                            wire.send(x,reply,proof["first_ticks"],phase=phase,period=period)
                            # The generic bench drops DI at the first response
                            # capture. Here, follow the certificate's stricter peer.
                            tr = wire.transactions[-1]
                            for t in range(tr.captures[0],tr.captures[-1]+period//2):
                                wire.stream[3*t+1] |= x&1
                            for t in range(tr.captures[-1]+period//2,tr.end+1):
                                wire.stream[3*t+1] = wire.idle | (x&1)
                    raw = position.simulate(wire)
                    observed = wire.judge(list(zip(raw[::3],raw[1::3])),raw[2::3])
                    self.assertEqual(len(observed),lanes*256)
                    self.assertEqual(max(observed),proof["worst_clocks"])
                    frames += len(observed)
        self.assertEqual(frames,10752)
