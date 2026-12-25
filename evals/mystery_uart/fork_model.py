"""Claude Code's Gate 1 reference for passive multi-hypothesis UART recognition.

Edges arrive synchronized. Service is ideal (zero latency, no
scheduler, no contention). Nothing is ever committed, so emits is always [].
A set bit marks a possible interpretation. The 7E1 and 8N1 formats can
both survive indefinitely, and a strand that saw no complete frame stays alive.
"""

MAX_STRANDS = 16


def _sample_offsets(hyp, clock_hz):
    """Rounded bit centers relative to the start edge, start through stop."""
    baud = hyp["baud"]
    slots = 1 + hyp["data"] + (hyp["parity"] != "N") + 1
    return [((2 * j + 1) * clock_hz + baud) // (2 * baud) for j in range(slots)]


def _death_cycle(hyp, clock_hz, end_cycle, edges):
    """Run one strand alone; return its death cycle, or None if it survives."""
    data, parity = hyp["data"], hyp["parity"]
    if data not in (7, 8) or parity not in ("N", "E", "O") or hyp["stop"] != 1:
        raise ValueError("unsupported hypothesis: %r" % (hyp["id"],))
    offsets = _sample_offsets(hyp, clock_hz)
    last = len(offsets) - 1
    k = 0  # private cursor: edges[k] is the latest edge this strand has consumed

    while True:
        # Everything up to k is at or before the last stop center (or cycle 0),
        # so scanning from k + 1 makes the search strictly later.
        k += 1
        while k < len(edges) and edges[k][1] != 0:
            k += 1
        if k >= len(edges):
            return None
        start = edges[k][0]
        ones = 0

        for j, offset in enumerate(offsets):
            t = start + offset
            if t > end_cycle:  # end_cycle itself is still sampled
                return None
            # "<=" implements the tie rule: an edge at the sample cycle wins.
            while k + 1 < len(edges) and edges[k + 1][0] <= t:
                k += 1
            level = edges[k][1]
            if j == 0:
                ok = level == 0
            elif j <= data:  # bit order is irrelevant to parity and survival
                ones += level
                ok = True
            elif j < last:
                ok = (ones + level) % 2 == (1 if parity == "O" else 0)
            else:
                ok = level == 1
            if not ok:
                return t
        # Valid stop: rearm from this strand's own stop center.


def run(case):
    hyps = case["hyps"]
    if len(hyps) > MAX_STRANDS:  # trap whole case, never truncate
        return dict(masks=[[0, 0]], emits=[], overflow=True, trap=True)

    deaths = {}  # cycle -> bits dying there (coalesces same-tick deaths)
    for bit, hyp in enumerate(hyps):
        t = _death_cycle(hyp, case["clock_hz"], case["end_cycle"], case["edges"])
        if t is not None:
            deaths[t] = deaths.get(t, 0) | (1 << bit)

    mask = (1 << len(hyps)) - 1
    masks = [[0, mask]]
    for t in sorted(deaths):
        mask &= ~deaths[t]
        masks.append([t, mask])
    # An all-dead mask of 0 is an ordinary answer, not a trap.
    return dict(masks=masks, emits=[], overflow=False, trap=False)


# Counterexample to a shared frame cursor. Bit centers are at start + 8*j + 4.
# Both strands start at 8. 7N1 passes stop at 76 and rearms; 8N1 is still in
# its frame until 84. The low pulse 78..82 is therefore a start edge for 7N1
# only, and its start sample at 82 ties with the rising edge, reads 1, and dies.
# Rearming both strands at 84, or letting the sample beat the edge, wrongly
# yields [[0, 3]].
COUNTEREXAMPLE = dict(
    clock_hz=8,
    end_cycle=84,
    hyps=[
        dict(id="8N1", baud=1, data=8, parity="N", stop=1),
        dict(id="7N1", baud=1, data=7, parity="N", stop=1),
    ],
    edges=[[0, 1], [8, 0], [16, 1], [78, 0], [82, 1]],
)
COUNTEREXAMPLE_EXPECTED = dict(
    masks=[[0, 3], [82, 1]], emits=[], overflow=False, trap=False
)
