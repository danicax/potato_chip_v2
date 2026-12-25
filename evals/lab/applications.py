"""Application firmware candidate. The baseline backend remains reproducible."""
from arch.firmware import inject, sensor
from .s13 import capture, program as existing


def program(profile):
    kind, *args = profile.split("/")
    if kind == "pulse":
        pin, offset, width = args
        return inject.pulse(pin, 64 + int(offset), int(width))
    if kind == "stuck":
        return inject.stuck(int(args[0]))
    if kind == "rom":
        return inject.read_rom(bytes.fromhex("01 12 34 56 78 9a bc"), int(args[0]) * 9)
    if kind == "sensor":
        if args == ["sequence"]:
            return sensor.mcp9808({0x18: (401, 8191, 8191, 0, 1)})
        flags = int(args[1]) if len(args) > 1 else 7
        if not -4096 <= int(args[0]) <= 4095 or not 0 <= flags < 8:
            raise ValueError("out of range temperature or flags")
        return sensor.mcp9808({0x18: ((int(args[0]) & 8191) | flags << 13,)})
    if kind == "dual":
        return sensor.mcp9808({0x18: (0x40,), int(args[0]): (0x1ff0,)})
    if kind == "nack":
        return sensor.mcp9808({0x18: (401,)}, nack=args[0])
    return existing(profile)
