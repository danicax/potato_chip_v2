"""What a host can do at the pins: load slowly, stop half way, load a shorter program after a longer one, and read records back."""

from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from chip.asm import image
from chip import cosim
from chip.cosim import MEMORY, PINS, RTL, TOOLS

CLEAR, START, BEGIN, READ = 0x01, 0x02, 0x10, 0x60


def data(content):
    return [0x100 | b for b in content]


class Loader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.exe = Path(cls.folder.name, "loader.vvp")
        cosim.bench(cls.exe, "loader_tb", ROOT / "chip/tests/loader_tb.sv")

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def play(self, host):
        """(pins that are driven, at the end and ever), and the bytes read."""
        host = [0, *host]                           # nothing on the first clock after reset, as the manual asks (I-096). Found by the watcher
        if len(host) > 65536:                       # I-120, found by Astra: the last byte was dropped without a word
            raise ValueError("loader_tb.sv holds 65,536 clocks, and the first is the idle one that comes before the host's bytes")
        file = Path(self.folder.name, "host.hex")
        file.write_text("\n".join(f"{b:03x}" for b in host))
        option, report = cosim.note(self.exe)
        lines = subprocess.run([TOOLS / "vvp", "-n", self.exe, f"+n={len(host)}", f"+file={file}", *option], check=True, capture_output=True, text=True).stdout.split("\n")
        cosim.whole(report)
        seen = [line.split() for line in lines if line[:2] in ("P ", "B ")]
        return [s[2] + s[3] for s in seen if s[0] == "P"], [int(s[2], 16) for s in seen if s[0] == "B"]

    def test_as_many_clocks_as_the_bench_holds_and_no_more(self):
        """I-120, found by Astra. With the idle clock that `play` puts first, a 65,536th byte was dropped: no answer, and nothing said."""
        self.assertEqual(self.play([0] * 65534 + [0x70])[1], [2])
        with self.assertRaises(ValueError):
            self.play([0] * 65535 + [0x70])

    LONG = image(PINS, ["drive p1 1", "drive p2 1", "drive p4 1"])
    SHORT = image(PINS, ["drive p0 1"])

    def test_a_slow_host_may_pause_anywhere(self):
        rng = random.Random(1)
        host = [BEGIN]
        for b in data(self.SHORT):
            host += [0] * rng.choice((0, 0, 0, 1, 7)) + [b]
        pins, _ = self.play(host + [START] + [0] * 12)
        self.assertEqual(pins, ["0000001" + "0000001"])

    def test_groups_of_an_earlier_image_do_not_run(self):
        """I-026, found by Codex Desktop."""
        first = [BEGIN] + data(self.LONG) + [START] + [0] * 12 + [CLEAR, 0]
        pins, _ = self.play(first + [BEGIN] + data(self.SHORT) + [START] + [0] * 12)
        self.assertEqual(pins[-1], "0000001" + "0000001")
        for cut in (1, 3, 7, 9, 10, len(self.SHORT) - 1):  # half an image must not start anything, old or new
            pins, _ = self.play(first + [BEGIN] + data(self.SHORT[:cut]) + [START] + [0] * 12)
            self.assertEqual(int(pins[-1], 2), 0, f"started after {cut} bytes")

    def test_records_name_their_group_lane_and_clock(self):
        """I-027, found by Codex Desktop: the sender was missing from the first version of the stream."""
        content = image(PINS, [("sleep 9\nhost mask A B", 4), "host byte 7", "host stop"])
        _, read = self.play([BEGIN] + data(content) + [START] + [0] * 40 + [READ] * 48 + [0x70, 0x71, 0x72])
        records, i = [], 0
        while i < 48 and read[i]:
            size = 7 if read[i] & 0x80 else 5
            r = read[i:i + size]
            records.append((r[0] >> 4 & 7, r[0] >> 2 & 3, r[0] & 3, r[1] | r[2] << 8, *[r[k] | r[k + 1] << 8 for k in range(3, size, 2)]))
            i += size
        # kind, group, lane, clock, values. Lane j starts its sleep on clock 4 + j and is next allowed to issue on 16 + j. Kinds count from 1: byte 1, stop 3, mask 7
        self.assertEqual(sorted(records), sorted([(7, 0, j, t, 0, j) for j, t in ((0, 16), (1, 17), (2, 18), (3, 19))] +
                                                  [(1, 1, 0, 4, 7), (3, 2, 0, 4, 0)]))
        self.assertTrue(all(b == 0 for b in read[i:48]), "an empty stream reads as 0")
        self.assertEqual(read[-3:], [0b00010] * 3, "nothing wrong, room for a word, all lanes finished")


if __name__ == "__main__":
    unittest.main()
