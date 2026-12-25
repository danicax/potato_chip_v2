"""Run existing programs unmodified. The firmware selector never sees the oracle."""
from functools import lru_cache
from pathlib import Path

from arch.firmware import quick_io, shared_uart
from arch.lanes import Lanes, PACE
from chip import cosim
from chip.asm import image
from chip.run import parse

from .contract import HZ, Trace

EXAMPLES = Path(__file__).resolve().parents[2] / "chip" / "examples"


@lru_cache(None)
def program(profile):
    def example(name):
        return parse((EXAMPLES / (name + ".txt")).read_text())["program"]
    if profile == "uart-discovery":
        return shared_uart.at(HZ)
    if profile == "uart-rx":
        return example("uart_receive")
    if profile == "spi+uart":
        return example("spi_target") + example("uart_receive")
    if profile in ("i2c", "i2c+uart"):
        return quick_io.i2c(120) + (example("uart_receive") if "+" in profile else [])
    return None


def capture(stimulus, code, rtl=False):
    """Drive the pins in closed loop and replay those same pads on Verilog.
    The replay checks every drive, diagnostic and host byte, including drain.
    """
    pins = stimulus["pins"]
    clocks = stimulus["clocks"]
    if stimulus["hz"] != HZ:
        raise ValueError("wrong clock")
    image(pins, code)
    m = Lanes(pins, most=4, together=True)
    out = m.load(code)
    prev = {p: "Z" for p in pins}
    changes = {p: [] for p in pins}
    peer = dict(prev)
    queue = {}
    for pin, events in stimulus["inputs"].items():
        for tick, level in events:
            queue.setdefault(tick, []).append((pin, level))
    pads = []
    for t in range(clocks):
        for pin, level in queue.get(t, ()):
            peer[pin] = level
        levels = {}
        for pin in pins:
            if out[pin] != prev[pin]:
                changes[pin].append((t, out[pin]))
            # Resolve pulled-up open-drain wires. For an illegal drive the
            # ownership judge still sees the actual output-enable and value.
            levels[pin] = "0" if "0" in (peer[pin], out[pin]) else "1"
        if rtl:
            pads.append([int(levels[p]) for p in pins] + [1] * (7 - len(pins)))
        prev = out
        m.drive(levels)
        out = m.step(1)

    if rtl:
        large = clocks > 65536
        flags = (f"-Pbench.ROOM={clocks + cosim.DRAIN}",) if large else ()
        r = cosim.compare(cosim.rename(code, pins), pads, exe=cosim.build(flags=flags), room=large, pace=PACE)
        if r.host != m.host or r.full != m.full or [c.late for c in r.contexts] != [c.late for c in m.contexts]:
            raise AssertionError("host/flag mismatch between interactive run and replay")
    return Trace(clocks, changes, m.host, any(c.late for c in m.contexts), m.full is not None, bool(m.faults))
