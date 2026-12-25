"""Judge UART prefix legality by enumerating codebooks independently of both backends."""

from bisect import bisect_right
from functools import lru_cache


@lru_cache(None)
def prefixes(data, parity):
    # Generate all strings, then retain just the ones satisfying the format.
    width = data + (parity != "N")
    allowed = [set() for _ in range(width+2)]
    for x in range(1 << width):
        word = format(x, f"0{width}b")
        if parity != "N" and (word.count("1") % 2 == 1) != (parity == "O"):
            continue
        frame = "0" + word[::-1] + "1"
        for i in range(len(frame)):
            allowed[i].add(frame[:i+1])
    return allowed


def oracle(case):
    rate, end = case["clock_hz"], case["end_cycle"]
    times, levels = zip(*case["edges"])
    assert times[0] == 0 and levels[0] == 1 and times[-1] <= end
    assert all(a < b for a, b in zip(times, times[1:]))
    assert all(level == 1 - (i % 2) for i, level in enumerate(levels))
    kills = {}
    for i, h in enumerate(case["hyps"]):
        assert h["stop"] == 1 and h["parity"] in ("N", "E", "O") and h["data"] in (7, 8)
        table = prefixes(h["data"], h["parity"])
        offsets = []
        for j in range(len(table)):
            q, rem = divmod((2*j+1)*rate, 2*h["baud"])
            offsets.append(q + (rem >= h["baud"]))
        last = 0
        for t in times[1::2]:
            if t <= last:
                continue
            observed = ""
            for delta, legal in zip(offsets, table):
                last = t+delta
                if last > end:
                    break
                observed += str(levels[bisect_right(times, last)-1])
                if observed not in legal:
                    kills[last] = kills.get(last, 0) | (1 << i)
                    break
            else:
                continue
            break
    alive = (1 << len(case["hyps"]))-1
    masks = [[0, alive]]
    for cycle in sorted(kills):
        alive &= ~kills[cycle]
        masks.append([cycle, alive])
    return dict(masks=masks, emits=[], overflow=False, trap=False)


def judge(expected, actual):
    for key in ("overflow", "trap"):
        if actual[key] is not False:
            return key
    if actual["emits"] != []:
        return "premature output"
    if actual["masks"] != expected["masks"]:
        return "wrong survivors or sample time"
    return "pass"
