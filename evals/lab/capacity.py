"""Fill sensor data memory, then read every entry from two interleaved targets."""
import argparse
import json
from random import Random

from arch.firmware.sensor import mcp9808
from chip.asm import image
from .firmware_bus import FirmwareBus, PINS


def exercise(rtl):
    rng = Random(4301)
    # Avoid aliasing: every sample differs, including the last word at 255.
    values = rng.sample(range(65536), 250)
    samples = {0x18: values[:119], 0x1f: values[119:]}
    try:
        mcp9808({**samples, 0x1f: samples[0x1f] + [0]})
    except ValueError:
        pass
    else:
        raise AssertionError("accepted a 251st sample")
    program = mcp9808(samples)
    bus = FirmwareBus(program, 120)
    schedule = [a for a, seq in samples.items() for _ in seq]
    rng.shuffle(schedule)
    # Both streams must hold the last value when their samples run out.
    schedule.extend([0x1f, 0x18] * 2)
    position = {a: 0 for a in samples}
    rejected = 0

    def read(a, register=5):
        if not bus.try_lock():
            raise AssertionError("bus lock leaked")
        try:
            return int.from_bytes(bus.transfer(a, bytes([register]), 2), "big")
        finally:
            bus.unlock()

    for i, address in enumerate(schedule):
        if i % 31 == 0:
            if read(address, 6) != 0x54 or read(address, 7) != 0x400:
                raise AssertionError("corrupted identity")
        if i % 25 == 0:
            bus.arm_nack(("write", "pointer", "read")[(i // 25) % 3])
            try:
                read(address)
            except OSError as error:
                if str(error) != "I2C NACK":
                    raise
                rejected += 1
            else:
                raise AssertionError("ignored a requested NACK")
        expected = samples[address][min(position[address], len(samples[address]) - 1)]
        actual = read(address)
        if actual != expected:
            raise AssertionError((i, address, position[address], expected, actual))
        position[address] += 1
    bus.check(rtl)
    return dict(level="RTL replay" if rtl else "model", samples=len(values), imageBytes=len(image(PINS, program)),
                addresses=len(samples), reads=len(schedule), nacks=rejected, padClocks=len(bus.pads),
                counterWraps=len(bus.pads) // 65536, overflowRejected=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", action="store_true")
    print(json.dumps(exercise(parser.parse_args().rtl), indent=2))
