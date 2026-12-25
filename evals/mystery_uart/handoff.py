"""Event-driven test of transfer from grouped UART state to 16 private cursors.

All active cursors see each wire transition and deadline. The parent keeps
running through the copy. After seeding, each child observes those same
events until atomic publication. No decision consults a future sample.
"""

from typing import NamedTuple


class Cursor(NamedTuple):
    origin: int
    index: int
    shift: int
    due: int


ARMED = Cursor(0, -1, 0, -1)


def advance(h, s, tick, low_edge, level, hz):
    if s == ARMED:
        if not low_edge:
            return s
        origin, j, shift = tick, 0, 0
    else:
        if tick != s.due:
            return s
        origin, j, shift = s.origin, s.index, s.shift
        if j == 0:
            if level:
                return None
        elif j <= h["data"]:
            shift |= level << (j-1)
        elif j == h["data"]+1 and h["parity"] != "N":
            if (bin(shift).count("1")+level) % 2 != (h["parity"] == "O"):
                return None
        else:
            return ARMED if level else None
        j += 1
    baud = h["baud"]
    return Cursor(origin, j, shift, origin+((2*j+1)*hz+baud)//(2*baud))


def expand(groups):
    states = {}
    for (_, state), bits in groups.items():
        while bits:
            one = bits & -bits
            i = one.bit_length()-1
            assert i not in states
            states[i] = state
            bits ^= one
    return states


def step_grouped(groups, hyps, event):
    # One cursor per distinct baud and frame state. Split only at a
    # format-dependent boundary. Armed or re-aligned cursors can merge.
    updated = {}
    for (baud, state), bits in groups.items():
        if state.index < 8:
            new = advance(hyps[(bits & -bits).bit_length()-1], state, *event)
            if new is not None:
                key = (baud, new)
                updated[key] = updated.get(key, 0) | bits
            continue
        while bits:
            one = bits & -bits
            new = advance(hyps[one.bit_length()-1], state, *event)
            if new is not None:
                key = (baud, new)
                updated[key] = updated.get(key, 0) | one
            bits ^= one
    return updated


def step_private(states, hyps, event):
    updated = {}
    for i, state in states.items():
        new = advance(hyps[i], state, *event)
        if new is not None:
            updated[i] = new
    return updated


def simulate(case, request=0, startup=1, period=1, forward=True):
    """Check the full cursor set against an uncapped, always-private implementation.

    The transition function is shared. The separate codebook oracle checks
    the externally observable mask. Only cycles with no state update are skipped.
    """
    assert startup >= 1 and period >= 1 and request >= 0
    hz, end, hyps = case["clock_hz"], case["end_cycle"], case["hyps"]
    edges = iter(case["edges"])
    edge = next(edges, None)
    ref = {i: ARMED for i in range(len(hyps))}
    groups = {}
    for i, h in enumerate(hyps):
        key = (h["baud"], ARMED)
        groups[key] = groups.get(key, 0) | (1 << i)
    child = {}
    reserved = []
    admitted = committed = None
    tick, level, pos = 0, 1, 0
    masks = [[0, (1 << len(hyps))-1]]
    while tick <= end:
        falling = False
        if edge is not None and edge[0] == tick:
            level = edge[1]
            falling = not level
            edge = next(edges, None)
        event = (tick, falling, level, hz)
        ref = step_private(ref, hyps, event)
        if committed is None:
            groups = step_grouped(groups, hyps, event)
            parent = expand(groups)
            if admitted is None and tick >= request and 0 < len(parent) <= 16:
                admitted = tick
                reserved = sorted(parent)
                copy_tick = tick + startup
            if admitted is not None:
                if forward:
                    child = step_private(child, hyps, event)
                if tick == copy_tick:
                    i = reserved[pos]
                    if i in parent:
                        child[i] = parent[i]
                    pos += 1
                    copy_tick += period
                    if pos == len(reserved):
                        committed = tick
                        groups.clear()
        else:
            child = step_private(child, hyps, event)
        current = parent if committed is None else child
        if current != ref:
            raise ValueError(f"handoff state differs at clock {tick}")
        mask = sum(1 << i for i in current)
        if mask != masks[-1][1]:
            masks.append([tick, mask])
        # After the equality check, the next deadline is identical on both sides.
        future = [end+1]
        if edge is not None:
            future.append(edge[0])
        if tick < request:
            future.append(request)
        if admitted is not None and committed is None:
            future.append(copy_tick)
        future.extend(s.due for s in current.values() if s.due > tick)
        tick = min(future)
    return dict(masks=masks, emits=[], overflow=False, trap=False), dict(
        admitted=admitted, committed=committed, reserved=len(reserved))
