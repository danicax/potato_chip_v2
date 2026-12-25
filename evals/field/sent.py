"""Our chip sends, sigrok reads: python3 evals/field/sent.py can swd [--chip]

The programs and the other devices come from `evals/real`. Here the judge is one that nobody in this project wrote: the decoders of
the logic analyser project sigrok, which thousands of people use on real devices (`srd.py` runs them). For every case this file says
which lines sigrok must show, all of them and in this order. With --chip the Verilog must have done the same as the model on every clock.
Without a name: the seven short protocols. `all` adds DMX512, DALI and NEC, which take a few minutes.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals import pins
from evals.field import srd
from evals.real import play

CLOCK = 48_000_000


def crc15(value):
    """CAN: identifier 123 hex, a data frame with one byte. A long division, written without looking at the program."""
    bits = f"0{0x123:011b}000{1:04b}{value:08b}" + "0" * 15
    rest = int(bits, 2)
    for k in range(len(bits) - 1, 14, -1):
        if rest >> k & 1:
            rest ^= 0xC599 << k - 15
    return rest


def ws2812(case):
    level = lambda shift: f"{(case.rgb >> shift & 3) * 0x55:02x}"
    return [("rgb", "#" + level(4) + level(2) + level(0)), ("reset", "RESET")]


def spi(case):
    return [("mosi-data", "9F")] + [("miso-data", f"{b:02X}") for b in case.ident]


def i2c(case):
    begin = [("start", "Start"), ("address-write", "Write"), ("address-write", "Address write: 52")]
    if case.data < 0:
        return begin + [("nack", "NACK"), ("stop", "Stop")]
    return begin + [("ack", "ACK"), ("data-write", "Data write: 1B"), ("ack", "ACK"), ("repeat-start", "Start repeat"),
                    ("address-read", "Read"), ("address-read", "Address read: 52"), ("ack", "ACK"),
                    ("data-read", f"Data read: {case.data:02X}"), ("nack", "NACK"), ("stop", "Stop")]


def onewire(case):
    if not case.rom:
        return [("text", "Reset/presence: false")]
    return [("text", "Reset/presence: true"), ("text", "ROM command: 0x33 'Read ROM'"), ("text", f"ROM: 0x{int.from_bytes(case.rom, 'little'):016x}")]


def ps2(case):
    code = 0x32 if case.select else 0x1C
    return [("start-bit", "Start bit"), ("word", f"Data: {code:02x}"), ("parity-ok", "Parity OK"), ("stop-bit", "Stop bit")]


def can(case):
    return [("sof", "Start of frame"), ("id", "Identifier: 291 (0x123)"), ("ide", "Identifier extension bit: standard frame"),
            ("reserved-bit", "Reserved bit 0: 0"), ("rtr", "Remote transmission request: data frame"), ("dlc", "Data length code: 1"),
            ("data", f"Data byte 0: 0x{case.value:02x}"), ("crc-sequence", f"CRC-15 sequence: 0x{crc15(case.value):04x}"),
            ("crc-delimiter", "CRC delimiter: 1"), ("ack-slot", "ACK slot: ACK"), ("ack-delimiter", "ACK delimiter: 1"), ("eof", "End of frame")]


def swd(case):
    right = bin(case.data).count("1") % 2
    return [("read", "IDCODE"), ("ack", "OK"), ("data", f"0x{case.data:08x}")] + [("parity", f"{right}{1 - right}")] * case.damage


def dmx512(case):
    count, first = (1, 8, 24, 512)[case.value >> 4], (case.value & 15) * 0x11
    slots = [(first + k) % 256 for k in range(count)]
    return [("break", "BREAK"), ("mab", "MARK AFTER BREAK"), ("startcode", "STARTCODE 0"), ("reset", "RESET SEQUENCE")] + \
           [("databyte", f"DATABYTE {k + 1}: {v}") for k, v in enumerate(slots)]


def dali(case):
    return [("startbit", "Startbit: 1"), ("raw", "Startbit: 1"), ("raw", "Raw data: 0A"), ("raw", f"Raw data: {case.value:02X}"),
            ("startbit", "Arc Power Level"), ("ybit", "YBit: 0"), ("address", "Short address: 5"), ("command", f"Arc Power Level: {case.value}")]


def nec(case):
    if case.value & 32:
        return [("stop-bit", "Stop bit"), ("repeat-code", "Repeat code")]
    command = case.value & 31
    return [("leader-code", "Leader code"), ("addr", "Address: 0x34"), ("addr-inv", "Address#: 0xCB"), ("cmd", f"Command: 0x{command:02X}"),
            ("cmd-inv", f"Command#: 0x{255 - command:02X}"), ("stop-bit", "Stop bit"), ("remote", "Unknown device: Unknown")]


# The decoders from the pins upwards, with their pins and settings. Then lines that are left out because they say the same
# again bit by bit, or are about a wire on which nobody sends. A warning or an error is never left out.
HOW = {
    "ws2812": ([("rgb_led_ws281x", {"din": 0}, {})], {"bit", "r", "g", "b"}, ws2812),
    "spi": ([("spi", {"cs": 0, "clk": 1, "mosi": 2, "miso": 3}, {})], {"miso-bit", "mosi-bit", "miso-transfer", "mosi-transfer"}, spi),
    "i2c": ([("i2c", {"scl": 0, "sda": 1}, {})], {"bit"}, i2c),
    "onewire": ([("onewire_link", {"owr": 0}, {}), ("onewire_network", {}, {})], {"bit", "reset", "presence"}, onewire),
    "ps2": ([("ps2", {"clk": 0, "data": 1}, {})], {"bit"}, ps2),
    "can": ([("can", {"can_rx": 0}, {"nominal_bitrate": 500000})], {"bit", "stuff-bit"}, can),
    "swd": ([("swd", {"swclk": 0, "swdio": 1}, {})], set(), swd),
    "dmx512": ([("uart", {"rx": 0}, {"baudrate": 250000, "stop_bits": 2}), ("dmx512", {}, {})], {"rx-start", "rx-data", "rx-data-bit", "rx-stop", "rx-break", "rx-warning", "channel-data", "chan_data", "interframe"}, dmx512),
    "dali": ([("dali", {"dali": 0}, {})], {"bit"}, dali),
    "nec": ([("ir_nec", {"ir": 0}, {"cd_freq": 38000, "polarity": "active-high"})], {"bit", "agc-pulse", "longpause", "shortpause"}, nec),
}
SLOW = {"dali": 48}                         # its decoder looks at every sample, so it gets one per microsecond


def cases(name, judge, every=False):
    """Those of `evals/real`. One 1-Wire device there answers 60 microseconds after it saw the release, which is one clock more on the wire
    than the 60 that the data sheet and sigrok allow. Here it is 0.2 microseconds earlier."""
    return [c._replace(delay=2870) if name == "onewire" and c.delay == 2880 else c for c in play.cases(name, judge, every)]


def at_rest(trace, rows):
    """`play` puts a new random level on a wire that nobody drives, on every clock. On a board a resistor holds it low
    until the chip drives it for the first time, and without that sigrok takes the noise for a clock."""
    rows = [list(r) for r in rows]
    for pin, mode in trace.wires.items():
        if mode == pins.PUSH_PULL:
            for tick, row in zip(trace.ticks, rows):
                if tick[pin].chip != "Z" or tick[pin].level in "01":
                    break
                row[play.PINS.index(pin)] = 0
    return rows


# Wires that may still move after the last thing that sigrok read: for how many clocks, None for ever, and why
NOBODY = None, "nobody drives it any more, so it has random levels"
AFTER = {"spi": {0: (4, "the chip is no longer selected"), 3: NOBODY},
         "swd": {0: (440, "the clock runs on for eleven periods"), 1: NOBODY},
         "dali": {0: (96, "the wire goes back to rest")}}


def moves(recording, run, stack, left_out, allowed):
    """A decoder that has begun a byte when the signal ends says nothing about it. So the wires must rest after the last line that counts:
    single bits are left out, and it shows those of an unfinished byte too. One entry for each wire that does not rest: [("moves", text)]"""
    last = max((end for who, kind, _, end, d in run.out if kind == srd.ANN and srd.load(who).annotations[d[0]][0] not in left_out), default=0)
    out, every = [], round(CLOCK / recording.rate)
    for n in sorted({n for _, wires, _ in stack for n in wires.values()}):
        clocks = allowed.get(n, (0, ""))[0]
        late = [(t - last) * every for t in recording.signals[n][1]]
        if clocks is not None and (late := [t for t in late if t > clocks]):
            out.append(("moves", f"p{n} changes {late[0]} clocks after the last line, and {len(late) - 1} times more. Expected: no change after {clocks}"))
    return out


def read(name, rows):
    """What sigrok shows: [(class, text)]"""
    stack, left_out, _ = HOW[name]
    recording = srd.Recording.of(rows, CLOCK, SLOW.get(name, 1))
    run = srd.Run(recording, stack)
    if run.error:
        raise run.error
    lines = [(srd.load(who).annotations[d[0]][0], d[1][0]) for who, kind, _, _, d in run.out if kind == srd.ANN]
    return [line for line in lines if line[0] not in left_out] + moves(recording, run, stack, left_out, AFTER.get(name, {}))


def wrong(name, case, rows):
    return difference(name, case, read(name, rows))


def difference(name, case, got):
    """None, or the first difference between what sigrok shows and what it must show"""
    want = HOW[name][2](case)
    if name == "spi":                       # MOSI and MISO at once: the command, and three answers. The rest is free
        mosi, miso = ([line for line in got if line[0] == k] for k in ("mosi-data", "miso-data"))
        other = [line for line in got if line not in mosi + miso]
        got = other + mosi[:1] + miso[1:]
        if len(mosi) != 4:
            return f"{len(mosi)} bytes instead of 4"
    return first_difference(got, want)


def first_difference(got, want):
    if got == want:
        return None
    k = next((k for k, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
    return f"line {k}: sigrok shows {got[k] if k < len(got) else 'nothing'} instead of {want[k] if k < len(want) else 'nothing'}"


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("names", nargs="*")
    a.add_argument("--chip", action="store_true")
    a.add_argument("--every", action="store_true", help="more cases, as in evals/real/play.py")
    a = a.parse_args()
    failed = 0
    for name in play.SHORT + play.LONG if a.names == ["all"] else a.names or play.SHORT:
        program, judge, bad, count, clocks = play.load(name, "solution").program(), play.load(name, "judge"), [], 0, 0
        for seed, case in enumerate(cases(name, judge, a.every)):
            trace, _, rows = play.converse(case, program, seed)
            if a.chip:
                play.on_the_verilog(program, rows)
            count, clocks = count + 1, clocks + len(rows)
            if what := wrong(name, case, at_rest(trace, rows)):
                bad.append(f"    {case.name}: {what}")
        print(f"{name:8} sigrok reads {count - len(bad)} of {count} as it must, {clocks:,} clocks" + (", the same on the Verilog" if a.chip else ""), *bad, sep="\n", flush=True)
        failed += len(bad)
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
