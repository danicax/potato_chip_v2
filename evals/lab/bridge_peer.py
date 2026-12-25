"""Closed-loop SPI peer and independent UART decoder for the scheduled bridge.

The SPI peer sees only CS, SCLK and MOSI. Its next reply depends on the byte
it actually received. A late reply deliberately violates the timing budget.
"""
import argparse
import json
from random import Random

from arch.firmware.parallel_io import bridge
from arch.lanes import Lanes, PACE
from chip import cosim
from chip.asm import image

PINS = ("rx", "tx", "cs", "sclk", "mosi", "miso")


def frame(byte):
    return [0, *(byte >> i & 1 for i in range(8)), 1]


class Peer:
    def __init__(self, delay):
        self.delay = delay
        self.selection = None
        self.commands = []
        self.reply = 0x5a
        self.bits = []
        self.miso = 1
        self.sclk = None
        self.change = None

    def tick(self, t, out):
        selected = out["cs"] == "0"
        clk = out["sclk"]
        if not selected:
            if self.selection is not None:
                if len(self.bits) != 8 or clk != "0" or t != self.selection + 168:
                    raise AssertionError(("bad SPI release", t, self.bits))
                self.commands.append(int("".join(self.bits), 2))
                self.reply = self.commands[-1] ^ 0xa5
                self.selection = None
                self.miso = 1
            if clk == "1":
                raise AssertionError(("clock outside CS", t))
        else:
            if self.selection is None:
                if clk != "0":
                    raise AssertionError(("wrong idle polarity", t))
                self.selection, self.bits, self.change = t, [], t + self.delay
            elif clk != self.sclk:
                if clk == "1":
                    if t != self.selection + 10 + 20 * len(self.bits) or out["mosi"] not in ("0", "1"):
                        raise AssertionError(("bad SPI capture", t))
                    self.bits.append(out["mosi"])
                elif clk == "0" and t == self.selection + 20 * len(self.bits):
                    if len(self.bits) < 8:
                        self.change = t + self.delay
                else:
                    raise AssertionError(("bad SPI fall", t))
            if t == self.change:
                self.miso = self.reply >> (7 - (t - self.selection) // 20) & 1
        self.sclk = clk
        return self.miso


def trial(count, delay, rtl, *, interval=440, phase=0):
    code = bridge()
    image(PINS, code)
    m = Lanes(PINS, most=4, together=True)
    out = m.load(code)
    rng = Random(4320)
    commands = list(range(256))
    rng.shuffle(commands)
    commands = [commands[i % 256] for i in range(count)]
    replies = [0x5a] + [v ^ 0xa5 for v in commands[:-1]]
    tx, pads, starts = [], [], []
    rx = [1] * (321 + phase)
    for byte in commands:
        starts.append(len(rx))
        for bit in frame(byte):
            rx.extend([bit] * 40)
        rx.extend([1] * (interval - 400))
    rx.extend([1] * 800)
    peer = Peer(delay)
    for t, level in enumerate(rx):
        if out["rx"] != "Z" or out["miso"] != "Z":
            raise AssertionError(("drive on peer pin", t))
        miso = peer.tick(t, out)
        tx.append(out["tx"])
        levels = {p: "1" if v == "Z" else v for p, v in out.items()}
        levels.update(rx=str(level), miso=str(miso))
        if rtl:
            pads.append([int(levels[p]) for p in PINS] + [1])
        m.drive(levels)
        out = m.step(1)
    if m.host or m.faults or m.full is not None or any(c.late for c in m.contexts):
        raise AssertionError("unexpected host data, fault, overflow or missed deadline")
    if peer.commands != commands or peer.selection is not None:
        raise AssertionError("lost or corrupted SPI commands")
    if rtl:
        large = len(pads) > 65536
        flags = (f"-Pbench.ROOM={len(pads) + cosim.DRAIN}",) if large else ()
        replay = cosim.compare(cosim.rename(code, PINS), pads, exe=cosim.build(flags=flags),
                               room=large, pace=PACE)
        if replay.host or replay.faults or replay.full is not None or any(c.late for c in replay.contexts):
            raise AssertionError("unexpected replay diagnostics")
    # Sample each 8N1 frame at its bit centres, including start and stop.
    errors = 0
    for start, byte in zip(starts, replies):
        bits = [tx[start + 624 + 20 + i*40] for i in range(10)]
        if bits[0] != "0" or bits[9] != "1":
            raise AssertionError(("missing reply frame", start))
        errors += bits[1:9] != list(map(str, frame(byte)[1:9]))
    return dict(delay=delay, phase=phase, commands=count, wrongReplies=errors, padClocks=len(rx),
                interval=interval, level="RTL replay" if rtl else "model")


def sweep(rtl):
    trials = [trial(17, delay, rtl, interval=441) for delay in range(16)]
    trials.extend(trial(513, 8, rtl, phase=p) for p in (0, 1))
    if any(r["wrongReplies"] for r in trials if r["delay"] <= 8):
        raise AssertionError("failed inside required response window")
    if not trials[15]["wrongReplies"]:
        raise AssertionError("late-response control went undetected")
    return trials


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", action="store_true")
    print(json.dumps(sweep(parser.parse_args().rtl), indent=2))
