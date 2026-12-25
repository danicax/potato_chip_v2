"""Decode actual selects and edges, irrespective of the controller schedule."""

from evals.cards import spi as c
from evals.judges import byte, edges, require


def frames(trace):
    for t, row in enumerate(trace.ticks):
        for pin in ("cs", "sck", "mosi"):
            require(row[pin].chip == "Z" and row[pin].level in ("0", "1"),
                    "controller-pin", f"{pin} at {t}")
        require(row["miso"].peers["peer"] == "Z", "miso-owner", f"clock {t}")
        require(row["miso"].level != "X", "miso-unknown", f"clock {t}")
    cs, sck = trace.levels("cs"), trace.levels("sck")
    on, off = edges(cs, "1", "0"), edges(cs, "0", "1")
    require(cs.startswith("1") and cs.endswith("1") and len(on) == len(off) == len(c.COMMANDS),
            "select", f"{len(on)} selections, {len(off)} deselections")
    require(all(bit == "0" for bit, idle in zip(sck, cs) if idle == "1"),
            "polarity", "SCK high while deselected")
    transitions = [t for t in range(1, len(sck)) if sck[t] != sck[t-1]]
    for i, (start, end) in enumerate(zip(on, off)):
        clocks = [t for t in transitions if start < t < end]
        require(sck[start] == sck[end-1] == "0" and len(clocks) == 16,
                "clock-count", f"frame {i} has {len(clocks)} edges")
        yield start, clocks, end


def data(trace, case):
    mosi, miso = trace.levels("mosi"), trace.levels("miso")
    result = []
    previous = 0
    for i, (_, clocks, _) in enumerate(frames(trace)):
        rises = clocks[::2]
        command = byte(mosi[t] for t in rises)
        require(command == c.COMMANDS[i], "command", f"frame {i} got {command:02X}")
        require(all(miso[t] in "01" for t in rises), "sample-drive", f"frame {i}")
        value = byte(miso[t] for t in rises)
        expected = 0xA5 if previous & 1 else 0x5A
        require(value == expected, "reply", f"frame {i} got {value:02X}, expected {expected:02X}")
        result.append(value)
        previous = command
    return bytes(result).hex(" ").upper()


def timing(trace, case):
    mosi, miso = trace.levels("mosi"), trace.levels("miso")
    idle = 0
    worst = 0
    for start, clocks, end in frames(trace):
        require(set(miso[idle:start]) <= {"Z"}, "idle-drive", f"before select {start}")
        require(clocks[0]-start >= c.HALF and end-clocks[-1] >= c.HALF,
                "cs-margin", f"select {start}")
        require(all(b-a == c.HALF for a, b in zip(clocks, clocks[1:])),
                "half-period", f"select {start}")
        for rise, fall in zip(clocks[::2], clocks[1::2]):
            for pin, line in (("MOSI", mosi), ("MISO", miso)):
                require(line[rise] in "01" and set(line[rise-c.SETUP:rise+1]) == {line[rise]},
                        "setup", f"{pin} at {rise}")
                require(set(line[rise:fall]) == {line[rise]}, "hold", f"{pin} at {rise}")
        require(set(miso[clocks[0]:end]) <= {"0", "1"}, "frame-drive", f"select {start}")
        release = miso.find("Z", end, end + c.RELEASE + 1)
        require(release >= 0, "release", f"deselect {end}")
        worst = max(worst, release-end)
        idle = release
    require(set(miso[idle:]) == {"Z"}, "idle-drive", "after last release")
    return f"Z after ≤{worst} clk"
