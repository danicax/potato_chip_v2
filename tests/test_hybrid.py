from dataclasses import replace
import unittest
from chip import asm
from v2.builder import Frame, Action, Rules, compile_profile, example, legacy
from v2.bench import Wire, measure
from v2.challenge import tidal
from v2.pin_judge import check, selftest


class Hybrid(unittest.TestCase):
    def test_profiles(self):
        for args in [dict(frame=Frame(pins=(0,0,1,2))),dict(frame=Frame(rx_bits=17)),
                     dict(frame=Frame(tx_bits=0)),dict(frame=Frame(pins=(0,1,2,7))),
                     dict(rules=Rules(route=(1,4))),dict(rules=Rules(matched=Action(xor=256))),
                     dict(rules=Rules(matched=Action(lookup=True,add=True))),
                     dict(rules=Rules(),variant="fused"),dict(lanes=3),dict(table=[1]*15),
                     dict(fallback="lookup"),dict(frame=Frame(timeout=0)),dict(fallback="unbounded")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                compile_profile(**args)
        for n in (1,2,4):
            self.assertEqual(example("mixed",lanes=n).worst_clocks,{1:5,2:6,4:10}[n])
            with self.assertRaises(ValueError):
                example("mixed",lanes=n,earliest_capture={1:5,2:6,4:10}[n])
        self.assertEqual(legacy(["x"],["wait x 1"]),asm.image(["x"],["wait x 1"]))
        with self.assertRaises(ValueError):
            legacy(["x"],["wait x 1"]*3,groups=2)

    def test_claude(self):
        self.assertEqual(selftest(),12)
        w=tidal()
        w.judge(*w.run())

    def test_unsupported_images_stay_quiet(self):
        p=example("lookup")
        raw=p.image
        images=[raw[:25]+raw[60:], raw[:25]+raw[6:], raw[:15], raw[:-1],
                raw[:7]+bytes([2])+raw[8:],raw[:8]+bytes([3])+raw[9:],
                raw[:9]+bytes([0])+raw[10:]]
        for i,im in enumerate(images):
            with self.subTest(i=i):
                w=Wire(replace(p,image=im))
                w.send(5,0,4)
                trace,status=w.run()
                self.assertFalse(status[-1]&1)
                self.assertFalse(any(oe for _,oe in trace))

    def test_watchdog_and_reload(self):
        p=example("echo",frame=Frame(rx_bits=1,tx_bits=1,timeout=12))
        w=Wire(p)
        w.tick(w.state(0,1),4)
        w.tick(w.state(1,1),21)
        w.tick(n=9)
        end=w.t
        w.load(p.image)
        w.send(1,1,4)
        pins,status=w.run()
        self.assertTrue(any(mask==8 for _,mask in pins[end-30:end]))
        self.assertTrue(status[end-1]&32)
        self.assertFalse(pins[end-1][1])
        self.assertEqual(w.judge(pins,status),[3])

    def test_abort_before_and_after_accept(self):
        for after in (False,True):
            p=example("state")
            w=Wire(p)
            w.send(9,9,12)
            tr=w.transactions.pop()
            cut=tr.start+(1 if after else -1)
            del w.stream[3*cut:]
            w.tick(n=16)
            w.send(17,26 if after else 17,4)
            pins,status=w.run()
            second=w.transactions[0]
            self.assertEqual(status[second.end],67)
            self.assertTrue(all(not z[1] for z in pins[cut+4:second.start]))
            self.assertEqual(check(pins,second.start,second.captures,second.end,second.expected),3)

    def test_late_firmware_drain(self):
        p=example("mixed")
        # Corrupt the advertised budget. The builder would reject this
        # before loading. The pin must remain released even with a late TX.
        w=Wire(replace(p,image=p.image[:12]+bytes([0])+p.image[13:]))
        w.send(200,0,4)
        w.send(1,164,4)
        pins,status=w.run()
        a,b=w.transactions
        self.assertTrue(all(oe==0 for _,oe in pins[a.start:a.end]))
        self.assertEqual(status[a.end],0x4b)  # miss and aborted frame
        self.assertEqual(check(pins,b.start,b.captures,b.end,b.expected),3)
        self.assertEqual(status[b.end],0x4b)  # sticky until clear

    def test_mirror_committed_stores(self):
        # Ordinary host TAKE -> ST updates all 16 entries through the real
        # 16-bit data path. A store to address 16 must not alias entry 0.
        p=example("lookup",lanes=1)
        code="\n".join(f"take A\nst A 0 {i}" for i in range(17))
        cpu=legacy(["di","ck","cs","do"],[(code,1,{i:i for i in range(16)})])
        w=Wire(replace(p,image=cpu[:6]+p.image[6:25]+cpu[6:]))
        for i in range(17):
            w.send(i&15,i if i<16 else 200,4)
            for b in [0,i+200,0x55]:
                w.tick(ui=b,data=1)
            w.tick(n=12)
            w.send(i&15,i+200 if i<16 else 200,4)
        self.assertEqual(w.judge(*w.run()),[3]*34)

    def test_filtered_pulse(self):
        f=Frame(glitch_filter=True)
        w=Wire(example("xor",frame=f))
        w.send(0x81,0x24,8,period=16)
        # One false sampling edge on a long quiet low clock.
        glitch=w.transactions[0].start-16*7-5
        w.stream[glitch*3+1] ^= 2
        self.assertEqual(w.judge(*w.run()),[5])

    def test_single_group_handler(self):
        self.assertEqual(measure("extended","mixed",groups=1)["worst_observed"],10)
