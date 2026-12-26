"""Compare the original loader and the CRC candidate through external pins only."""
from hashlib import sha256

from chip import host
from experiments import loader_guard as guard, registered_oe as oe
from v2 import bounded_i2c
from v2.bench import Wire
from v2.boundary_bus import simulator
from v2.builder import example

check = oe.require


class Port:
    def __init__(self, tick, slow=False):
        self.tick, self.slow = tick, slow
        self.reset()

    def reset(self):
        self.strobe = 0
        for ctl in [2]*4 + [3]*6:
            check(not self.tick(3 if self.slow else 0, 4, ctl) & 0xff00, "drive on reset")

    def send(self, items):
        for data, byte in items:
            if self.slow:
                ui = byte if data else byte | 128
                self.tick(ui, 4 | self.strobe, 3)
                self.strobe ^= 128
                for _ in range(5):
                    q = self.tick(ui, 4 | self.strobe, 3)
                    check(not q & 0xff00, "drive while loading over strobe")
            else:
                q = self.tick(byte, 4 | (128 if data else 0), 3)
                check(not q & 0xff00, "drive during fast load")
        return q >> 16

    def status(self):
        return self.send([(False, 0x77)] * 4)

    def probe(self, p, expected):
        check(self.status() == 3, "engine not ready")
        w = Wire(p)
        begin = w.t
        w.send(0x12, expected, p.earliest_capture, period=12)
        # The harness samples before each active edge. tick returns the new
        # drive state, so capture on the previous edge, without reading internals.
        pins = [(0, 0)] * begin
        q = 0
        for i in range(begin, w.t):
            pins.append((q & 255, q >> 8 & 255))
            q = self.tick(0xf7 if self.slow else 0x77, w.stream[3*i+1] | self.strobe, 3)
        tr, = w.transactions
        from v2.pin_judge import check as grade
        delay = grade(pins, tr.start, tr.captures, tr.end, expected, 3, False, False)
        check(delay == 3 and self.status() == 3, "reply or status mismatch")

    def reject(self, talk):
        self.send(talk)
        for _ in range(12):
            check(not self.tick(0, 4, 3) & 0xff00, "drive on bad image")
        check(self.status() & 128, "undetected damaged load")
        # A new START must not resurrect an image that failed verification.
        self.send([(False, 2)])
        check(self.status() & 128, "error not sticky")


def run():
    p = example("xor")
    corrupted = bytearray(p.image)
    check(corrupted[19] == 0xa5, "moved XOR constant")
    corrupted[19] ^= 1
    ref = Port(simulator())
    for image, expected in [(p.image, 0xb7), (corrupted, 0xb6), (p.image, 0xb7)]:
        ref.send(host.load(image))
        ref.probe(p, expected)
    dut = simulator(guard.design())
    fast = Port(dut)
    images = (p.image, example("mixed").image, bounded_i2c.image())
    tests = []
    for image in images:
        talk = guard.load(image)
        for bit in range(8 * len(image)):
            byte, shift = divmod(bit, 8)
            index = 6 + byte
            original = talk[index]
            talk[index] = (True, original[1] ^ (1 << shift))
            fast.reject(talk)
            talk[index] = original
        tests.append(dict(bytes=len(image), image_sha256=sha256(image).hexdigest(),
                          bit_flips=8 * len(image)))
    talk = guard.load(p.image)
    for index in range(2, 6):
        for bit in range(4):
            bad = list(talk)
            bad[index] = False, talk[index][1] ^ (1 << bit)
            fast.reject(bad)
    for i in range(len(p.image)):
        fast.reject(talk[:6+i] + [(False, 2)])
    for bad in (host.load(p.image), talk[:4]+talk[5:], talk[:3]+talk[2:],
                talk[:8]+[(False, 0x43)]+talk[8:]):
        fast.reject(bad)
    # Reset and tile disable during the checksum and data, then issue only
    # the suffix. Never give a partially loaded image a fresh authorization.
    for ctl in (1, 2):
        for i in range(2, len(talk)):
            fast.send(talk[:i])
            for _ in range(4):
                check(not dut(0, 4, ctl) & 0xff00, "drive on interrupt")
            fast.reject(talk[i:])
    fast.send(talk)
    fast.probe(p, 0xb7)
    slow = Port(dut, slow=True)
    slow.send(talk)
    slow.probe(p, 0xb7)
    bad = talk[:6] + [(True, x) for x in corrupted] + [(False, 2)]
    slow.send(bad)
    check(slow.status() & 128, "strobe corruption missed")
    slow.send(talk)
    slow.probe(p, 0xb7)
    return dict(candidate_sha256=sha256(guard.design().encode()).hexdigest(),
                silent_control=[183,182,183], images=tests, checksum_flips=16,
                truncated=len(p.image), malformed=4, interruptions=2*(len(talk)-2),
                strobe_corruption_recovered=True)


if __name__ == "__main__":
    print(run())
