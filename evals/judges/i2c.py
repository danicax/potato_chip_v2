"""Find controller framing and SCL pulses, then check both ends of SDA."""

from evals.cards import i2c as c
from evals.judges import byte, edges, require


def bus(trace):
    for t, row in enumerate(trace.ticks):
        for pin, line in row.items():
            require(line.chip in ("0", "Z") and line.peers["peer"] in ("0", "Z"),
                    "open-drain", f"{pin} at {t}")
        require(row["scl"].chip == "Z", "stretch", f"chip held SCL at {t}")
    scl = trace.levels("scl")
    sda = trace.levels("sda")
    host = "".join(row["sda"].peers["peer"] for row in trace.ticks)
    chip = "".join(row["sda"].chip for row in trace.ticks)
    # Find intended START and STOP even if a stuck target masks one of them.
    changes = [t for t in range(1, len(scl))
               if scl[t-1:t+1] == "11" and host[t] != host[t-1]]
    require(len(changes) == 2 and host.startswith("Z") and host[changes[0]] == "0"
            and host[changes[1]] == "Z", "framing", "expected one START and one STOP")
    start, stop = changes
    falls, rises = edges(scl, "1", "0"), edges(scl, "0", "1")
    require(scl[0] == scl[-1] == "1" and len(falls) == len(rises) >= 10
            and start < falls[0] and rises[-1] < stop,
            "pulses", "missing or misplaced clocks")
    require(sda[start-1:start+1] == "10" and sda[stop-1:stop+1] == "01",
            "masked-frame", "START or STOP hidden on SDA")
    return sda, host, chip, start, stop, falls, rises


def data(trace, case):
    sda, host, chip, start, stop, falls, rises = bus(trace)
    addressed = case == "write"
    expected = [c.ADDRESS[case] << 1] + ([c.PAYLOAD] if addressed else [])
    acks = []
    for n, value in enumerate(expected):
        i = n * 9
        require(i + 9 < len(rises), "missing-byte", f"byte {n}")
        for bit in range(i, i+8):
            require(chip[rises[bit]] == "Z", "data-owner", f"bit {bit}")
        got = byte(sda[t] for t in rises[i:i+8])
        require(got == value, "address" if not n else "payload", f"got {got:02X}")
        a, b = rises[i+8], falls[i+9]
        require(set(host[a:b]) == {"Z"}, "ack-owner", f"controller drove ACK {n}")
        require(set(chip[a:b]) == ({"0"} if addressed else {"Z"}),
                "ack" if addressed else "foreign-ack", f"byte {n} at {a}")
        acks.append("ACK" if addressed else "NACK")
    require(len(rises) == 9 * len(expected) + 1, "pulses", "extra clocks before STOP")
    # The only legal sinks are the two ACKs, including low-phase handover.
    # A second driver pulling low during a zero data bit is otherwise invisible.
    windows = [(falls[i], rises[i+1]) for i in (8, 17)] if addressed else []
    for t, drive in enumerate(chip):
        if drive != "Z":
            require(any(a <= t < b for a, b in windows), "data-owner", f"SDA at {t}")
    return " ".join(acks)


def timing(trace, case):
    sda, host, chip, start, stop, falls, rises = bus(trace)
    require(start >= c.MIN_FREE and len(sda)-stop >= c.MIN_FREE, "bus-free", "short idle")
    require(falls[0]-start >= c.START_HOLD, "start-hold", f"START at {start}")
    require(stop-rises[-1] >= c.STOP_SETUP, "stop-setup", f"STOP at {stop}")
    for i, (fall, rise) in enumerate(zip(falls, rises)):
        require(rise-fall >= c.MIN_LOW, "low", f"SCL low at {fall}")
        if i+1 < len(falls):
            require(falls[i+1]-rise >= c.MIN_HIGH, "high", f"SCL high at {rise}")
    require(all(b-a == c.LOW+c.HIGH for a, b in zip(falls, falls[1:])),
            "period", "expected 400 kHz")
    delays = []
    for i, (fall, rise) in enumerate(zip(falls, rises)):
        end = falls[i+1] if i+1 < len(falls) else stop
        for line in (sda, host, chip):
            require(len(set(line[rise-c.DATA_SETUP:rise+1])) == 1, "setup", f"SDA at {rise}")
            require(len(set(line[rise:end])) == 1, "hold", f"SDA at {rise}")
        if case == "write" and i % 9 == 8:
            # Measure OE, even when the preceding bit or the STOP also sinks SDA.
            on = chip.find("0", fall, rise+1)
            require(on >= 0 and on-fall <= c.ACK_VALID, "ack-valid", f"ACK after {fall}")
            require(set(chip[on:end]) == {"0"}, "ack-glitch", f"ACK after {fall}")
            off = chip.find("Z", end, end + c.ACK_VALID + 1)
            require(off >= 0 and set(chip[end:off]) <= {"0"}, "ack-release", f"ACK at {end}")
            require(i+1 < len(rises) and set(chip[off:rises[i+1]+1]) == {"Z"},
                    "ack-release", f"reasserted after {off}")
            delays.append(on-fall)
    require(len(rises) == (19 if case == "write" else 10), "pulses", "incomplete transaction")
    return f"ACK ≤{max(delays)} clk" if delays else "NACK slot"
