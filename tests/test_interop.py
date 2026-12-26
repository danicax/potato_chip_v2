"""Fast checks for the targeted protocol peers, without decoder downloads."""
from hashlib import sha256
import json
from unittest import TestCase

from interop import targets
from interop.fetch import FILES,HERE
from interop.rig import image,oe,records_of,run
from interop.run import ROLES
from interop.receivers import timestamps


class ProtocolExpansion(TestCase):
    def test_evidence_inventory(self):
        result = json.loads((HERE/"results.json").read_text())
        self.assertEqual(result["rtl_sha256"],sha256(oe.design().encode()).hexdigest())
        self.assertEqual(set(result["roles"]),set(ROLES))
        self.assertEqual(len(ROLES),8)
        for name,(role,_) in ROLES.items():
            self.assertIn(name+"/pd.py",FILES)
            row = result["roles"][name]
            self.assertEqual(row["role"],role)
            self.assertEqual(row["status"],"pass")
            self.assertGreaterEqual(len(row["controls"]),2)
        self.assertEqual(sum(r["messages"] for r in result["roles"].values()),1827)
        self.assertEqual(sum(len(r["controls"]) for r in result["roles"].values()),30)

    def test_sd_every_crc_bit_and_recovery(self):
        # The card must reject each individually damaged CRC and then
        # respond on the same boot. The observer checks all 48 reply bits.
        program = image("sdcard_sd",["cmd","clk"],"ZZ")
        commands,answers,expected = [],[],[]
        for i in range(1,8):
            token = targets.token(0x48,0x100+i)
            commands.extend((token^(1<<i),token))
            answers.extend((None,targets.token(8,0x100+i)))
            expected.extend([(5,1),(1,i)])
        pads,windows = targets.sd_peer(commands)
        out,enable,host = run("sdcard_sd",program,pads,targets.HZ)
        self.assertEqual(records_of(host),expected)
        targets.sd_pins(pads,windows,60,answers,out,enable)
        bad = bytearray(enable)
        bad[windows[-1][1]+4] = 1
        with self.assertRaisesRegex(ValueError,"release"):
            targets.sd_pins(pads,windows,60,answers,out,bad)
        bad = bytearray(out)
        bad[windows[-1][0]+60-3] ^= 1
        with self.assertRaisesRegex(ValueError,"setup"):
            targets.sd_pins(pads,windows,60,answers,bad,enable)

    def test_volatile_memory_starts_protected(self):
        prog = image("microwire",["cs","sk","si","so"],"ZZZZ",range(64))
        peer = targets.MemoryPeer()
        peer.exchange(1,12,0xabcd)
        peer.exchange(2,12,12)
        peer.exchange(0,48)
        peer.exchange(1,12,0xabcd)
        peer.exchange(2,12,0xabcd)
        out,enable,host = run("microwire",prog,peer.pins,targets.HZ)
        self.assertEqual(records_of(host),[(5,12),(1,12,12),(3,12,0xabcd),(1,12,0xabcd)])
        targets.memory_pins(peer,out,enable)
        # Clear and reload must restore the initial contents.
        again = targets.MemoryPeer()
        again.exchange(2,12,12)
        out,enable,host = run("microwire",prog,again.pins,targets.HZ)
        targets.memory_pins(again,out,enable)
        self.assertEqual(records_of(host),[(1,12,12)])

    def test_timestamp_checker_across_wrap(self):
        pads = bytes(65535)+bytes([1,0,1])
        records = [(1,0,0,1,(9,)),(1,0,0,3,(10,))]
        timestamps(pads,records,1,lambda i:[2])
        with self.assertRaisesRegex(ValueError,"timestamps"):
            timestamps(pads,records,1,lambda i:[1])

    def test_sd_short_phase_after_end_bit(self):
        # Minimized from the 68th request of seed 20261226. End-bit high
        # lasts 45 clocks, then the peer holds the clock low for 58 clocks.
        # The former post-frame CRC loop slipped by one response clock.
        program = image("sdcard_sd",["cmd","clk"],"ZZ")
        full,windows = targets.sd_peer([targets.token(0x48,0x11b)])
        last = 180+47*120
        pads = full[:last]+bytes([1])*75+bytes([3])*45+bytes([1])*58+bytes([3])*62+full[last+240:]
        out,enable,host = run("sdcard_sd",program,pads,targets.HZ)
        self.assertEqual(records_of(host),[(1,0x1b)])
        targets.sd_pins(pads,windows,60,[targets.token(8,0x11b)],out,enable)
