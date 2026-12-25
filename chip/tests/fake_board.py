"""An imitation of Tiny Tapeout's demo board and its MicroPython firmware, with our Verilog in place of the chip.

It offers what chip/board.py uses, under the names that the documentation of tt-micropython-firmware gives: the pins from the host's view (`uio_in` is what the board writes), `uio_oe_pico`,
`reset_project(True)` for a chip in reset, `clock_project_PWM`. It is strict where a board is not: writing or enabling a pin that the chip drives is an error, not a short circuit.

`pace` is how long the board takes for one access, in ps. `skew` lets the bits of a byte change one after the other, in a random order. `duty` is the part of a period in which the clock is high."""

import hashlib
import random
import subprocess
from types import ModuleType, SimpleNamespace

from chip.cosim import MEMORY, ROOT, RTL, TOOLS

BENCH = ROOT / "chip/tests/live_tb.sv"


def build(rtl=RTL):
    sources = [BENCH, *rtl, MEMORY]
    exe = ROOT / "build/cosim" / f"live_{hashlib.sha256(b''.join(p.read_bytes() for p in sources)).hexdigest()[:16]}.vvp"
    if not exe.exists():
        exe.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([TOOLS / "iverilog", "-g2012", "-s", "live_tb", "-o", exe, *map(str, sources)], check=True)
    return exe


class Port:
    """Eight pins as the firmware shows them: `port.value` is the byte, `port[3]` one pin"""

    def __init__(self, get, put=None):
        self.get, self.put = get, put

    @property
    def value(self):
        return self.get()

    @value.setter
    def value(self, byte):
        if self.put is None:
            raise AttributeError("this port can only be read")
        self.put(int(byte), 0xFF)

    def __getitem__(self, i):
        return self.get() >> i & 1

    def __setitem__(self, i, bit):
        if self.put is None:
            raise AttributeError("this port can only be read")
        self.put(int(bool(bit)) << i, 1 << i)


class Board:
    def __init__(self, exe=None, pace=1_500_000, skew=0, duty=0.5, seed=0, world=0x7F, harm=lambda uo: uo, plus=()):
        self.rng, self.pace, self.skew, self.duty, self.harm = random.Random(seed), pace, skew, duty, harm
        self.sim = subprocess.Popen([TOOLS / "vvp", "-n", exe or build(), *plus], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.ui, self.uio, self.oe, self._mode, self.enabled, self.apply_configs = 0, 0, 0, 0, None, True
        for i in range(7):
            self.tell(1, 8 + i, world >> i & 1)
        self.tell(1, 15, self.rng.getrandbits(1))           # nobody drives it yet
        for i in range(8):
            self.tell(1, i, self.rng.getrandbits(1))
        self.tell(1, 17, 0)
        self.tell(1, 16, 0)
        self.ui_in = Port(lambda: self.ui, self.write_ui)
        self.uio_in = Port(lambda: self.uio, self.write_uio)
        self.uio_oe_pico = Port(lambda: self.oe, self.write_oe)
        self.uo_out = Port(lambda: self.harm(self.look()[0]))
        self.uio_out = Port(lambda: self.look()[1])
        self.shuttle = SimpleNamespace(tt_um_lanes=SimpleNamespace(enable=self.enable))

    # ---------------------------------------------------------------- the simulation at the other end
    def tell(self, *three):
        print(*three, file=self.sim.stdin)

    def passes(self, ps):
        while ps > 0:                                       # the bench counts in 32 bits
            self.tell(0, min(int(ps), 10 ** 9), 0)
            ps -= 10 ** 9

    def look(self):
        self.passes(self.pace)
        self.tell(2, 0, 0)
        self.sim.stdin.flush()
        uo, out, oe = self.sim.stdout.readline().split()
        if "x" in uo + oe or "z" in uo + oe:
            raise AssertionError(f"undecided pins: uo {uo}, enables {oe}")
        if int(oe, 2) & self.oe:
            raise AssertionError(f"the board and the chip drive the same pin: {oe} and {self.oe:08b}")
        return int(uo, 2), int(out.replace("x", "0"), 2)

    def close(self):
        self.tell(4, 0, 0)
        self.sim.stdin.close()
        self.sim.wait()
        self.sim.stdout.close()

    @property
    def mode(self):
        return self._mode

    @mode.setter
    def mode(self, mode):
        """Only now does the board drive ui. Until then the pins had random levels."""
        self._mode = mode
        for i in range(8):
            self.tell(1, i, self.ui >> i & 1 if mode else self.rng.getrandbits(1))

    def change(self, first, old, new, mask):
        pins = [i for i in range(8) if mask >> i & 1 and (old ^ new) >> i & 1]
        self.rng.shuffle(pins)
        for i in pins:
            self.tell(1, first + i, new >> i & 1)
            self.passes(self.rng.randint(0, self.skew))

    # ---------------------------------------------------------------- what the firmware offers
    def write_ui(self, byte, mask):
        self.passes(self.pace)
        new = self.ui & ~mask | byte & mask
        self.change(0, self.ui, new, 0xFF if self._mode else 0)
        self.ui = new

    def write_uio(self, byte, mask):
        self.passes(self.pace)
        new = self.uio & ~mask | byte & mask
        self.change(8, self.uio, new, self.oe)              # pins that are inputs only remember it
        self.uio = new

    def write_oe(self, byte, mask):
        self.passes(self.pace)
        new = self.oe & ~mask | byte & mask
        for i in range(8):
            if (new & ~self.oe) >> i & 1:
                self.tell(1, 8 + i, self.uio >> i & 1)
        self.oe = new

    def enable(self):
        self.enabled = True
        self.tell(1, 17, 1)
        return True                                         # the firmware returns something else if it refuses

    def reset_project(self, stop):
        self.passes(self.pace)
        self.tell(1, 16, int(not stop))

    def clock_project_PWM(self, hz):
        self.passes(self.pace)
        period = round(1e12 / hz) if hz else 0
        high = round(period * self.duty)
        self.tell(3, high, period - high)

    def modules(self):
        """What `import ttboard...` finds on the board"""
        board, mode = ModuleType("ttboard.demoboard"), ModuleType("ttboard.mode")
        board.DemoBoard = SimpleNamespace(get=lambda: self)
        mode.RPMode = SimpleNamespace(SAFE=0, ASIC_RP_CONTROL=1)
        return {"ttboard": ModuleType("ttboard"), "ttboard.demoboard": board, "ttboard.mode": mode}
