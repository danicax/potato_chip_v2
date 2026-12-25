"""Which conversations the sweeps in evals/far take (I-065).

Every ninth conversation was the rule. For I2C that was wrong twice. The six kinds of interruption repeat with a period of six, so every ninth took
49 repeated STARTs and no stuck clock or interrupted STOP. Every ninth of each kind, the first repair, took all kinds, but a byte with its ACK has
nine clocks, so every stuck clock it took was at the same place in the byte, where the chip has already let go of SDA. None of its 60 conversations
asked the chip to release SDA when the watchdog ends a stuck clock, which is the very failure that I-065 is about. Codex Desktop found that (M-0505)
and proposed this rule: of each kind of interruption every eighth, so that all nine places in the byte come up, of the other kinds every ninth, and
always both conversations that hold SCL up to the watchdog's limit, the four random ones and every conversation with such a release. 94 of 465.

UART and USB took every ninth too: 5 of 38 and 7 of 55, with none of the conversations made for a limit (a tie, a start bit of one clock,
rates at the edge, a short end of packet, the two USB conversations that must report an error). They are few, so all of them are taken now.
With all of them, uneven edges change the UART answer in every fifth trial, which the five never showed (draws.py).

A speed claim for I2C still needs all 465: review/assurance/I2C_MARGINS.md.
"""
from collections import Counter

from evals.threeway import cases

INTERRUPTED = {f"{level}-{how}" for level in ("low", "high") for how in ("restart", "stop", "stuck")}


def family(name):
    """As review/assurance/i2c_matrix.family, which cannot be imported here without a loop: write-8-high-stuck -> high-stuck, foreign-bit1-0 -> foreign"""
    parts = name.split("-")
    if parts[-1] in ("stop", "restart", "stuck") and parts[-2] in ("high", "low"):
        return "-".join(parts[-2:])
    return parts[0]


def releases(case):
    """the watchdog ends a stuck clock while the chip holds SDA low, for an ACK or a zero that it sends, and the chip has to let go in time"""
    return any(change.rule == "i2c-timeout-release" for change in case.changes)


def sample(name, speed):
    every = list(cases(name, speed, 91, 4))
    if name != "i2c":
        return every
    seen, taken = Counter(), []
    for case in every:
        kind = family(case.name)
        if seen[kind] % (8 if kind in INTERRUPTED else 9) == 0 or kind in ("long", "random") or releases(case):
            taken.append(case)
        seen[kind] += 1
    return taken
