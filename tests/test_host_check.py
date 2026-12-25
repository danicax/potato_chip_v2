"""Bus contention, real FIFO backpressure and negative controls for I-244."""
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from v2 import host_check as host


class HostCheck(unittest.TestCase):
    def test_no_overlapping_transactions(self):
        for writes in [[(5, 0), (7, 42)], [(58, 0)], [(-1, 0)], [(0, 65536)]]:
            with self.assertRaises(ValueError):
                host.schedule(writes)
        with self.assertRaises(ValueError):
            host.schedule([(5, 1)], [6])
        bus = dict(host.cases(0, 244))["blocked"]
        self.assertEqual(bus[5:26], tuple(b for n in range(1, 8)
                                         for b in (0x117, 0x100 + n, 0x100)))

    def test_reject_bad_traces(self):
        bus = dict(host.cases(0, 244))["blocked"]
        trace = [(byte or 0, lost) for byte, lost in host.oracle(bus)]
        trace[-1] = (4, True)
        host.verify(bus, trace)
        for index, bad in ((25, (0, False)), (26, (0, True)),
                           (29, (9, True)), (-1, (0, True))):
            damaged = trace.copy()
            damaged[index] = bad
            with self.subTest(index=index), self.assertRaises(AssertionError):
                host.verify(bus, damaged)
        with self.assertRaises(AssertionError):
            host.verify(bus, trace[:-1])
        with self.assertRaises(AssertionError):
            host.verify(host.schedule(), trace)

    def test_reject_malformed_settings(self):
        # Only exercise public pins. A valid legacy program drives pin zero,
        # which makes even a transient launch of a rejected image visible.
        content = host.image(["p0"], ["drive p0 1"])
        settings = content[:6]
        images = {
            "valid": content,
            "duplicate": settings + content,
            "bad_address": content[:1] + bytes([1]) + content[2:],
            "bad_count": content[:2] + bytes([2]) + content[3:],
            "invalid_turns": content[:5] + bytes([2]) + content[6:],
        }
        build = host.ROOT / "build"
        build.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=build, prefix="host-loader-") as tmp:
            sources = [host.ROOT / p for p in (*host.SOURCES["v2"], host.MEMORY,
                                               "chip/tests/loader_tb.sv")]
            subprocess.run(["iverilog", "-g2012", "-s", "loader_tb", "-o", "loader.vvp",
                            *sources], cwd=tmp, check=True, timeout=60)
            for kind, content in images.items():
                with self.subTest(image=kind):
                    bus = [0, 0x10, *(0x100 | b for b in content), 2, *([0] * 12), 0x77]
                    Path(tmp, "host.hex").write_text("".join(f"{b:03x}\n" for b in bus))
                    lines = subprocess.run(["vvp", "-n", "loader.vvp", f"+n={len(bus)}",
                                            "+file=host.hex"], cwd=tmp, check=True, timeout=30,
                                           text=True, capture_output=True).stdout.splitlines()
                    status = [int(s.split()[2], 16) & 128 for s in lines if s.startswith("B ")]
                    driven = [int(s.split()[2], 2) for s in lines if s.startswith("P ")]
                    self.assertEqual(status, [0 if kind == "valid" else 128])
                    self.assertEqual([d for d in driven if d], [1] if kind == "valid" else [])

    def test_reaction_release_preserves_data(self):
        # A data transition coincident with OE going low risks a short
        # low pulse at the pad. Check a driven high on all stop paths.
        cfg = 0x688 | (1 << 102) | (0xff << 80) | (30 << 120)
        content = host.image([], ["sleep 128"]) + bytes([0x30, 0, 4]) + cfg.to_bytes(16, "little")
        # Each tuple is rst_n, {strobe,ui}, seven pads, ena.
        boot = ([(0, 0, 4, 1)] * 4 + [(1, 0, 4, 1), (1, 16, 4, 1)] +
                [(1, b + 256, 4, 1) for b in content] + [(1, 0, 4, 1)] * 3 +
                [(1, 2, 4, 1)] + [(1, 0, 4, 1)] * 10 + [(1, 0, 0, 1)] * 4 +
                [(1, 0, 2, 1)] * 5)
        build = host.ROOT / "build"
        build.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=build, prefix="host-release-") as tmp:
            sources = [host.ROOT / p for p in (*host.SOURCES["v2"], host.MEMORY,
                                               "chip/tests/wild_tb.sv")]
            subprocess.run(["iverilog", "-g2012", "-s", "wild_tb", "-o", "release.vvp",
                            *sources], cwd=tmp, check=True, timeout=60)
            for stop in ("clear", "reset", "deselect", "cs"):
                with self.subTest(stop=stop):
                    # Include the CS-only control in which the engine remains active.
                    interrupt = (int(stop != "reset"), int(stop == "clear"), 2, int(stop != "deselect"))
                    steps = boot + [interrupt] + [(1, 0, 4, 1)] * 10
                    events = []
                    for t, (rst, b, pads, ena) in enumerate(steps):
                        value = (rst << 16) | (ena << 17) | ((b >> 8) << 15) | (pads << 8) | (b & 255)
                        events.extend(f"{t*20000+1} {n} {(value>>n)&1}" for n in range(18))
                    events.append(f"{len(steps)*20000+1} 30 0")
                    Path(tmp, "events.txt").write_text("\n".join(events))
                    lines = subprocess.run(["vvp", "-n", "release.vvp", "+file=events.txt",
                                            "+period=20000"], cwd=tmp, check=True, timeout=30,
                                           text=True, capture_output=True).stdout.splitlines()
                    self.assertEqual([s.split()[2:] for s in lines if s.startswith("P ")],
                                     [["0001000", "0001000"], ["0000000", "0000000"]])
                    self.assertEqual([s for s in lines if s.startswith(("DIP ", "X "))], [])

    def test_rtl(self):
        for target in host.SOURCES:
            with self.subTest(target=target):
                d = host.run(target, count=3)["directed"]
                self.assertEqual(d["blocked"], {"records": [[4, 1], [5, 2], [6, 3], [7, 4]],
                                                "first_loss": 25})
                self.assertEqual(d["free"], {"records": [[4, 1], [5, 2], [6, 3], [7, 4], [25, 5]],
                                             "first_loss": None})
                self.assertEqual(d["pop_on_issue"], d["blocked"])
                self.assertEqual(d["pop_before_issue"], d["free"])


if __name__ == "__main__":
    unittest.main()
