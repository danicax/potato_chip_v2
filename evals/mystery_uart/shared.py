"""Non-fork baseline. Share a sample across every format with the same time cursor."""

from bisect import bisect_right
from heapq import heappop, heappush


def run(case, stats=None):
    hz, end = case["clock_hz"], case["end_cycle"]
    times, levels = zip(*case["edges"])
    starts = [t for t, v in case["edges"] if v == 0]
    events, groups = [], {}
    live = (1 << len(case["hyps"])) - 1
    changes = [[0, live]]
    reads = checks = 0
    peak_cursors = 0
    formats = {}

    def schedule(baud, start, bit, parity, members):
        cycle = start + ((2*bit+1)*hz + baud)//(2*baud)
        if cycle > end:
            return
        key = (cycle, baud, start, bit, parity)
        if key not in groups:
            heappush(events, key)
        groups[key] = groups.get(key, 0) | members

    def arm(baud, after, members):
        i = bisect_right(starts, after)
        if i < len(starts):
            schedule(baud, starts[i], 0, 0, members)

    for i, h in enumerate(case["hyps"]):
        if h["stop"] != 1 or h["parity"] not in ("N", "O", "E") or h["data"] not in (7, 8):
            raise ValueError("unsupported UART format")
        baud = h["baud"]
        mask = 1 << i
        by_format = formats.setdefault(baud, {})
        tag = str(h["data"])+h["parity"]
        by_format[tag] = by_format.get(tag, 0) | mask
        arm(baud, 0, mask)

    while events:
        key = heappop(events)
        cycle, baud, start, j, parity = key
        mask = groups.pop(key)
        f = formats[baud]
        level = levels[bisect_right(times, cycle)-1]
        reads += 1
        checks += bin(mask).count("1")
        bad = done = 0
        if j == 0 and level:
            bad = mask
        if j in (8, 9):
            # At sample 8, seven-bit formats test parity and eight-bit
            # formats absorb their last data bit. At 9 short frames end.
            wrong = "O" if parity == level else "E"
            bad |= mask & f.get(str(j-1)+wrong, 0)
        if j == 8:
            done = mask & f.get("7N", 0)
        if j == 9:
            done = mask & (f.get("8N", 0) | f.get("7E", 0) | f.get("7O", 0))
        if j == 10:
            done = mask
        if done:
            if level:
                arm(baud, cycle, done)
            else:
                bad |= done
        if bad:
            live &= ~bad
            if changes[-1][0] == cycle:
                changes[-1][1] = live
            else:
                changes.append([cycle, live])
        active = mask & ~(bad | done)
        if active:
            schedule(baud, start, j+1, parity ^ level, active)
        if stats is not None and done and active:
            # A short frame can rearm before the long frame's stop check.
            peak_cursors = max(peak_cursors, sum(k[1] == baud for k in events))
    if stats is not None:
        stats.update(group_samples=reads, per_hypothesis_samples=checks,
                     max_pending_cursors_per_baud=max(peak_cursors, int(reads > 0)))
    return dict(masks=changes, emits=[], overflow=False, trap=False)
