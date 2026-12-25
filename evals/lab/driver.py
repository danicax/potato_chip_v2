"""Optional offline run with three pinned Adafruit wheels. Run in a fresh Python process."""
from hashlib import sha256
from pathlib import Path
import sys
import types
import typing

from .bus import Master, ReferenceSensor
from .contract import judge
from .sensor import sensor_cases


def load_driver():
    folder = Path(__file__).resolve().parents[2] / "build/lab-wheels"
    wheels = []
    for row in Path(__file__).with_name("requirements.txt").read_text().splitlines():
        spec, digest = row.split(" --hash=sha256:")
        fname = spec.replace("-", "_").replace("==", "-") + "-py3-none-any.whl"
        wheel = folder / fname
        if not wheel.exists() or sha256(wheel.read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"Missing or changed {fname}. See evals/lab/README.md.")
        wheels.append(str(wheel))
    # The CPython host supplies only type names and MicroPython's const().
    # I2CDevice, register handling and the sensor driver come from the wheels.
    sys.path[:0] = wheels
    for mod, attrs in {
        "micropython": dict(const=lambda value: value),
        "busio": dict(I2C=Master),
        "circuitpython_typing": dict(ReadableBuffer=bytes, WriteableBuffer=bytearray),
        "circuitpython_typing.device_drivers": dict(I2CDeviceDriver=object),
        "typing_extensions": dict(Literal=typing.Literal),
    }.items():
        sys.modules[mod] = types.ModuleType(mod)
        vars(sys.modules[mod]).update(attrs)
    import adafruit_mcp9808
    for name in ("adafruit_mcp9808", "adafruit_bus_device.i2c_device", "adafruit_register.i2c_bits"):
        if not any(sys.modules[name].__file__.startswith(w + "/") for w in wheels):
            raise RuntimeError(f"unexpected driver import for {name}")
    return adafruit_mcp9808.MCP9808


def verify(case, bus):
    if bus.locked or bus.inputs != case.inputs:
        raise AssertionError(f"{case.name}: bus lock or master pin sequence")
    judge(case, bus.trace)


def main():
    driver = load_driver()
    bank = {c.name: c for c in sensor_cases()}
    for speed in (120, 480):
        for raw in (-640, -1, 0, 1, 401, 2000):
            bus = Master(ReferenceSensor(raw), speed)
            device = driver(bus)
            if device.temperature != raw / 16:
                raise AssertionError(f"temperature at {raw}/16")
            verify(bank[f"id-temp-{speed}-{raw}"], bus)
    for reg in (6, 7):
        target = ReferenceSensor(0)
        target.registers[reg] ^= 0xffff
        try:
            driver(Master(target, 120))
        except ValueError as err:
            if "Unable to find MCP9808" not in str(err):
                raise
        else:
            raise AssertionError("accepted corrupt identity")
    for stage in ("write", "pointer", "read"):
        bus = Master(ReferenceSensor(401), 120)
        device = driver(bus)
        bus.reset_trace()
        bus.target.registers[5] = 401  # Clear alarm flags for the retry cases.
        bus.target.nack = stage
        try:
            _ = device.temperature
        except OSError as err:
            if str(err) != "I2C NACK":
                raise
        else:
            raise AssertionError(f"silent {stage} NACK")
        if bus.locked or device.temperature != 25.0625:
            raise AssertionError("explicit application retry failed")
        verify(bank["nack-" + stage], bus)
    print("Reference target only: 12 temperatures, 2 corrupt identities and 3 NACK + application retries passed.")


if __name__ == "__main__":
    main()
