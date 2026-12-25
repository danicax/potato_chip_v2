"""Receive at bit centers. Independently measure runs between physical edges."""

from evals.cards import uart as c
from evals.judges import require
from evals.pins import CLOCK


def signal(trace):
    for t, row in enumerate(trace.ticks):
        line = row["tx"]
        require(line.peers["peer"] == "Z", "listener", f"peer drove TX at {t}")
        require(line.chip in ("0", "1"), "drive", f"TX {line.chip} at {t}")
    tx = trace.levels("tx")
    require(tx.startswith("1"), "idle", "TX must start high")
    return tx


def data(trace, case):
    tx = signal(trace)
    cursor = 0
    result = []
    for i, expected in enumerate(c.PAYLOAD):
        start = tx.find("0", cursor)
        require(start >= 0, "missing-frame", f"frame {i}")
        centers = [start + round((n + 0.5) * CLOCK / c.BAUD) for n in range(10)]
        require(centers[-1] < len(tx), "truncated", f"frame {i}")
        bits = "".join(tx[t] for t in centers)
        require(bits[0] == "0", "start", f"frame {i}")
        require(bits[-1] == "1", "stop", f"frame {i}")
        value = int(bits[1:9][::-1], 2)
        require(value == expected, "payload", f"frame {i} got {value:02X}")
        result.append(value)
        cursor = centers[-1] + 1
    require("0" not in tx[cursor:], "extra-frame", "TX low after last stop")
    return bytes(result).hex(" ").upper()


def timing(trace, case):
    tx = signal(trace)
    times = [t for t in range(1, len(tx)) if tx[t] != tx[t-1]]
    require(times and times[0] * c.BAUD <= CLOCK, "launch", "no start within one bit")
    count = 0
    worst = 0.0
    for a, b in zip(times, times[1:]):
        elapsed = (b-a) * c.BAUD
        bits = round(elapsed / CLOCK)
        require(bits >= 1, "glitch", f"pulse at {a} shorter than half a bit")
        error = abs(elapsed - bits * CLOCK) * 100 / (bits * CLOCK)
        require(error <= c.TOLERANCE_PERCENT, "baud", f"{a}..{b} off by {error:.2f}%")
        count += bits
        worst = max(worst, error)
    # Last mark can merge into idle. Its length in bits follows from the
    # final data byte's leading ones (UART sends the most significant bit last).
    tail = 1 + 8 - (c.PAYLOAD[-1] ^ 255).bit_length()
    require(tx[-1] == "1", "final-mark", "burst ended low")
    require(count + tail == 10 * len(c.PAYLOAD), "bit-count", f"{count} bits before final mark")
    require((len(tx)-times[-1]) * c.BAUD * 100 >= tail * CLOCK * (100-c.TOLERANCE_PERCENT),
            "short-stop", "final mark cut short")
    return f"max error {worst:.2f}%"
