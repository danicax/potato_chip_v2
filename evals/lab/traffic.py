"""48 MHz application workloads. Stimuli have no dependence on an implementation."""
from random import Random

from evals.mystery_uart import oracle, vectors
from evals.threeway.i2c import Controller, message, TIMEOUT
from .contract import Case, HZ
from .sensor import from_bus


def uart_in(c, at, data, widths, *, report=True):
    for i, bit in enumerate([0] + [(data >> j) & 1 for j in range(8)] + [1]):
        c.drive("rx", at, str(bit))
        if i == 9 and report:
            c.report(at, at + 80, "byte", data)
        at += widths[i]
    return at


def recovery_cases():
    # The old chip replies to 0x52. Stop the controller while the target
    # owns ACK, then restart without a reload. Vary the exact clock of a
    # second, unrelated byte. Its report can coincide with the timeout.
    for phase in ("low", "high"):
        for at in (8, 17, 26):
            for cpb in (120, 480):
                bus = Controller(cpb, "watchdog", 320)
                bus.start()
                bus.interrupt(message([0x11, 0xde]), at, phase, "stuck")
                raw = bus.finish(message([0x37]))
                timeout = next(e.clock for e in raw.events if e.kind == "timeout")
                for offset in (None, -4, 0, 4):
                    mixed = offset is not None
                    case = from_bus(raw, "concurrent" if mixed else "recovery",
                                    f"restart-{phase}-{at}-{cpb}-{offset}",
                                    "i2c+uart" if mixed else "i2c", True, ("rx",) if mixed else ())
                    if mixed:
                        uart_in(case, timeout - 380 + offset, 0xb6, [40] * 10)
                    yield case


def concurrent_cases():
    # SPI target and UART listener. Sweep UART stop sampling past the last
    # SPI fall so the two independent byte records compete for host service.
    for half in (10, 16):
        for gap in range(-8, 9):
            c = Case("concurrent", f"spi-uart-{half}-{gap}", "spi+uart", 1100,
                     ("cs", "sclk", "mosi", "miso", "rx"))
            first = 720 - 15 * half
            c.drive("cs", 0, "1")
            c.drive("cs", first - 2 * half, "0")
            c.drive("sclk", 0, "0")
            c.drive("mosi", 0, "0")
            cmd = (0x69 + gap) & 255
            for i in range(8):
                rise = first + 2 * i * half
                fall = rise + half
                c.drive("mosi", rise - half, str(cmd >> (7-i) & 1))
                c.drive("sclk", rise, "1")
                c.drive("sclk", fall, "0")
                c.expect("miso", rise - (half if i else 2 * half) + 1, rise - 1, str(0xb4 >> (7-i) & 1))
            c.drive("cs", fall + half, "1")
            c.expect("miso", fall + 1, fall + half, "Z")
            c.report(fall + 1, fall + 32, "byte", cmd)
            uart_in(c, fall + gap - 380, 0x96, [40] * 10)
            yield c


def serial_cases():
    # A fixed receiver is a baseline for a tracking receiver. Each case
    # requires all six bytes in order, including after a baud change.
    for direction in (-1, 1):
        for tenths in (0, 10, *range(20, 31), 40):
            for jitter in (0, 1):
                size = str(tenths // 10) if tenths % 10 == 0 else f"{tenths / 10:.1f}"
                c = Case("tracking", f"ramp-{direction}-{size}-{jitter}", "uart-rx",
                         3600, ("rx",))
                t = 300
                first = 0xaa if tenths == 0 and direction < 0 else 0x55
                for i, byte in enumerate((first, 0xaa, 0x00, 0xff, 0x81, 0x33)):
                    # Round cumulative edges, including the fractional steps.
                    scale = 2000 + direction * tenths * i
                    edges = [(scale * j + 25) // 50 for j in range(11)]
                    widths = [edges[j+1] - edges[j] + (jitter if j % 2 else -jitter) for j in range(10)]
                    t = uart_in(c, t, byte, widths) + 40
                yield c

    # Absolute edges at 48 MHz. Do not round the bit period once per bit.
    for baud in vectors.BAUDS:
        for fmt in vectors.FORMATS:
            n, parity = int(fmt[0]), fmt[1]
            for length in (1, 2):
                bits = []
                for value in (0x41, 0x43)[:length]:
                    data = [value >> i & 1 for i in range(n)]
                    bits += [0] + data
                    if parity != "N":
                        bits.append((sum(data) + (parity == "O")) % 2)
                    bits.append(1)
                tick = lambda i: 640 + (i * HZ + baud // 2) // baud
                end = tick(len(bits) + 1) - 1
                edges = [[0, 1]]
                for i, bit in enumerate(bits):
                    if bit != edges[-1][1]:
                        edges.append([tick(i), bit])
                wire = dict(clock_hz=HZ, end_cycle=end, edges=edges, hyps=vectors.hypotheses(vectors.BAUDS))
                survivors = oracle.oracle(wire)["masks"][-1][1]
                c = Case("discovery", f"{baud}-{fmt}-{length}", "uart-discovery", end + 840, ("rx", "end"))
                for at, bit in edges:
                    c.drive("rx", at, str(bit))
                c.drive("end", 0, "0")
                c.drive("end", end, "1")
                c.report(end + 1, end + 834, "mask", survivors)
                yield c


def bridge_cases():
    # Timed full duplex service. The application reserves one mode-0 SPI
    # slot per received byte and returns the simultaneous MISO byte on TX.
    # At the shortest spacing TX, RX and SPI overlap across transactions.
    for period in (440, 640, 960):
        for seed in (7, 29, 43, 83):
            rng = Random(seed)
            c = Case("bridge", f"uart-spi-{period}-{seed}", "uart-spi",
                     1600 + 16 * period, ("rx", "tx", "cs", "sclk", "mosi", "miso"))
            c.expect("tx", 0, 100, "1")
            c.expect("cs", 0, 100, "1")
            c.expect("sclk", 0, 100, "0")
            c.drive("miso", 0, "0")
            for i in range(16):
                command, reply = rng.randrange(256), rng.randrange(256)
                at = 320 + i * period
                start = uart_in(c, at, command, [40] * 10, report=False) + 24
                c.expect("cs", start, start + 2, "0")
                for j in range(8):
                    t = start + 20 * j
                    c.expect("mosi", t, t + 5, str(command >> (7-j) & 1))
                    c.drive("miso", t + 2, str(reply >> (7-j) & 1))
                    c.expect("sclk", t + 10, t + 11, "1")
                    c.expect("sclk", t + 20, t + 21, "0")
                c.expect("cs", start + 168, start + 170, "1")
                c.expect("mosi", start + 168, start + 172, "Z")
                for j, bit in enumerate([0] + [reply >> k & 1 for k in range(8)] + [1]):
                    t = start + 200 + j * 40
                    c.expect("tx", t, t + 2, str(bit))
            yield c
