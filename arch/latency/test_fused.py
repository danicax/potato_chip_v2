"""Check fused lane timing on the same independent SRAM/firmware bench as stock."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from chip import asm
from . import firmware, fused
from .test_firmware import BENCH, COMMANDS

ROOT = Path(__file__).resolve().parents[2]


class Fused(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / 'build/latency/fused-dev'
        scratch.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / 'lane_group.sv').write_text(fused.source())
        (self.folder / 'bench.sv').write_text(BENCH)

    def compile(self, commands):
        (self.folder / 'commands.hex').write_text(''.join(f'{n:02x}\n' for n in commands))
        subprocess.run(['iverilog', '-g2012', '-s', 'bench', f'-Pbench.COUNT={len(commands)}',
                        '-o', 'sim', 'bench.sv', 'lane_group.sv', ROOT / 'chip/rtl/tt_lanes.sv',
                        ROOT / 'pulse/rtl/sram_256x32_sim.v'], cwd=self.folder, check=True)

    def check(self, words, data, expected, delays):
        image = words + [0] * (256 - len(words))
        for address, value in data.items():
            image[255 - address // 2] |= value << (16 * (address % 2))
        (self.folder / 'image.hex').write_text(''.join(f'{w:08x}\n' for w in image))
        for lanes, delay in zip((1, 2, 4), delays):
            with self.subTest(lanes=lanes):
                sim = subprocess.run(['vvp', 'sim', f'+turns={lanes-1}'], cwd=self.folder,
                                     capture_output=True, text=True, timeout=30)
                self.assertEqual(sim.returncode, 0, sim.stdout[-500:] + sim.stderr)
                pairs = [tuple(map(int, s.split()[1:])) for s in sim.stdout.splitlines()
                         if s.startswith('reply ')]
                self.assertEqual(pairs, [(y, delay) for y in expected])

    def test_fused_programs(self):
        self.compile(COMMANDS)
        for name in firmware.NAMES:
            with self.subTest(program=name):
                expected = firmware.expected(name, COMMANDS) + firmware.expected(name, COMMANDS[:8])
                delays = {'register': (1, 2, 4), 'lookup': (2, 2, 4)}.get(name, (0, 0, 0))
                self.check(fused.words(name), firmware.data(name), expected, delays)

    def test_stock_programs_on_extended_hardware(self):
        commands = COMMANDS[:72]
        self.compile(commands)
        for name in firmware.NAMES:
            with self.subTest(program=name):
                code = asm.Lanes([], most=4).assemble(firmware.program(name))
                expected = firmware.expected(name, commands) + firmware.expected(name, commands[:8])
                delays = {'echo': (1, 2, 4), 'register': (3, 6, 12), 'lookup': (5, 8, 16)}
                self.check([asm.encode(*line) for line in code], firmware.data(name),
                           expected, delays.get(name, (2, 4, 8)))

    def test_non_emitting_ops_and_interleaved_stock_loads(self):
        commands = COMMANDS[:72]
        self.compile(commands)
        stream = commands + commands[:8]
        table = firmware.data('lookup')

        def code(*body):
            bg = len(body) + 3
            return [asm.encode('if', ('B', '!=', 0, bg), 1), asm.encode('set', ('S', 4), 1),
                    *body, asm.encode('goto', (2,), 1), asm.encode('put', ('B', 6), 1),
                    asm.encode('goto', (bg,), 1)]

        self.check(code(fused.alu(fused.RXALU, 'A', 'or', 0x81, send=False),
                        fused.alu(fused.TXALU, 'A', 'xor', 0xfc)),
                   {}, [(x | 0x81) ^ 0xfc for x in stream], (1, 2, 4))
        self.check(code(fused.rxld('A', 'S', 3, send=False), asm.encode('put', ('A', 7), 1)),
                   table, [table[(x & 3) + 4] for x in stream], (3, 4, 8))
        # A normal load after a forwarded one must not accidentally emit.
        self.check(code(fused.rxld('A', 0, 15), asm.encode('ld', ('A', 0, 1), 1)),
                   table, [table[x & 15] for x in stream], (2, 2, 4))


if __name__ == '__main__':
    unittest.main()
