"""Times of pulses and clocks, for the protocols in `programs/`"""
from bisect import bisect_left, bisect_right
from itertools import groupby


def grid(unit, most, off=0.01):
    """Times of one to `most` units, when the rate may be off by this part"""
    return [(unit * k / (1 + off), unit * k / (1 - off)) for k in range(1, most + 1)]


def pulses(rows, n):
    """[(first clock, level, how many clocks)] of signal n, from the moment when it first leaves the level at which it rests at the end"""
    at = [t for t in range(1, len(rows)) if rows[t][n] != rows[t - 1][n]]
    at = at[1:] if at and rows[at[0]][n] == rows[-1][n] else at
    return [(a, rows[a][n], b - a) for a, b in zip(at, at[1:])]


def runs(rows, *signals):
    """[(first clock, levels of these signals, how many clocks they stay so)]"""
    at, out = 0, []
    for levels, group in groupby(tuple(r[n] for n in signals) for r in rows):
        out.append((at, levels, len(list(group))))
        at += out[-1][2]
    return out


def clocked(rows, clock, low, high, period, lead):
    """The clock stays low and high for at least so many clocks, and its period is between two limits. `lead` says for a signal how long it must rest before
    the clock rises, and how long behind it: {signal: (before, behind)}. None, or the first time that is wrong."""
    found = runs(rows, clock)
    for at, (level,), clocks in found[1:-1]:
        if clocks < (low, high)[level]:
            return f"p{clock} stays {('low', 'high')[level]} for only {clocks} clocks, from clock {at}"
    rises = [at for at, (level,), _ in found[1:] if level]
    for a, b in zip(rises, rises[1:]):
        if b - a < period[0] or period[1] is not None and b - a > period[1]:
            return f"p{clock} rises again after {b - a} clocks, at clock {b}"
    for n, (before, behind) in lead.items():
        for at, _, _ in runs(rows, n)[1:]:
            last, coming = bisect_right(rises, at) - 1, bisect_left(rises, at)        # the same edge, if both change in the same clock. Then nobody knows what is read
            if last >= 0 and at - rises[last] < behind:
                return f"p{n} changes {at - rises[last]} clocks behind a rising clock, at clock {at}"
            if coming < len(rises) and rises[coming] - at < before:
                return f"p{n} changes only {rises[coming] - at} clocks before the clock rises, at clock {at}"
    return None
