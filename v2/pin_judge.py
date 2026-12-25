"""Independent pin-level response judge for potato_chip_v2; author: Claude Code."""


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _validate(trace, start, captures, end, expected, out_pin):
    if not captures:
        raise ValueError("arguments: captures is empty")
    if not all(_is_int(v) for v in [start, end, expected, out_pin] + captures):
        raise ValueError("arguments: indices, expected and out_pin must be ints")
    if out_pin < 0 or start < 1:
        raise ValueError("arguments: need out_pin >= 0 and start >= 1")
    if any(b <= a for a, b in zip([start] + captures, captures)):
        raise ValueError("arguments: captures must increase and follow start")
    if not captures[-1] < end < len(trace):
        raise ValueError("arguments: end must follow captures and lie in trace")
    if not 0 <= expected < (1 << len(captures)):
        raise ValueError("arguments: expected does not fit in captures")
    for i in range(start - 1, end + 1):
        if len(trace[i]) != 2 or not all(_is_int(v) for v in trace[i]):
            raise ValueError("arguments: unresolved sample at cycle %d" % i)


def check(trace, start, captures, end, expected, out_pin=3, lsb=False,
          open_drain=False):
    """Judge out_pin only; return enable latency or None, else raise ValueError."""
    captures = list(captures)
    _validate(trace, start, captures, end, expected, out_pin)
    count, last = len(captures), captures[-1]

    def enabled(i):
        return (trace[i][1] >> out_pin) & 1

    def level(i):
        if not enabled(i):
            return 1 if open_drain else None
        return (trace[i][0] >> out_pin) & 1

    if enabled(start - 1):
        raise ValueError("predrive: enabled at cycle %d" % (start - 1))
    first = next((i for i in range(start, last + 1) if enabled(i)), None)
    if open_drain:
        for i in range(start, end + 1):
            if enabled(i) and level(i):
                raise ValueError("open drain: driven high at cycle %d" % i)
    else:
        if first is None:
            raise ValueError("enable: output never enabled")
        # Push-pull drive must be continuous from first enable to last capture.
        for i in range(first, last + 1):
            if not enabled(i):
                raise ValueError("enable: dropped at cycle %d" % i)

    bits = [(expected >> (k if lsb else count - 1 - k)) & 1 for k in range(count)]
    for k, (cycle, want) in enumerate(zip(captures, bits)):
        got = level(cycle)
        if got is None:
            raise ValueError("enable: bit %d undriven at cycle %d" % (k, cycle))
        if got != want:
            raise ValueError("wrong bit: bit %d at cycle %d is %d, expected %d"
                             % (k, cycle, got, want))
        if level(cycle - 1) != want:
            raise ValueError("setup: bit %d not stable at cycle %d" % (k, cycle - 1))

    if enabled(end):
        raise ValueError("late release: still enabled at cycle %d" % end)
    for i in range(last + 2, end + 1):
        if enabled(i) and not enabled(i - 1):
            raise ValueError("enable: re-enabled at cycle %d" % i)
    # An open-drain leading 1 is a release, so its latency is unobservable.
    if open_drain and bits[0]:
        return None
    return first - start


def selftest():
    """Verify good traces pass; return how many broken controls are rejected."""
    start, captures, end = 4, [8, 12, 16, 20], 24
    high, low, off = (8, 8), (0, 8), (0, 0)

    def build(wire, drain=False, edits=None):
        trace = [off] * 28
        for i in range(5, 21):
            bit = wire[(i - 5) // 4]
            trace[i] = (off if drain else high) if bit else low
        for i, sample in (edits or {}).items():
            trace[i] = sample
        return trace

    a, b = (1, 0, 1, 0), (0, 1, 0, 1)
    good = [(a, 10, False, False, 1), (a, 5, True, False, 1),
            (a, 10, False, True, None), (b, 5, False, True, 1)]
    for wire, value, lsb, drain, latency in good:
        if check(build(wire, drain), start, captures, end, value,
                 lsb=lsb, open_drain=drain) != latency:
            raise ValueError("selftest: wrong latency for a good trace")

    controls = [  # (failure kind, sample edits, lsb, open_drain)
        ("wrong bit", {i: high for i in range(9, 13)}, False, False),
        ("wrong bit", {}, True, False),
        ("setup", {11: high}, False, False),
        ("predrive", {3: high}, False, False),
        ("enable", {12: off}, False, False),
        ("enable", {10: off}, False, False),
        ("enable", {23: low}, False, False),
        ("late release", {i: low for i in range(21, 25)}, False, False),
        ("open drain", {8: high}, False, True),
        ("wrong bit", {i: low for i in range(5, 9)}, False, True),
        ("setup", {7: low}, False, True),
        ("late release", {i: low for i in range(21, 25)}, False, True)]
    rejected = 0
    for kind, edits, lsb, drain in controls:
        try:
            check(build(a, drain, edits), start, captures, end, 10,
                  lsb=lsb, open_drain=drain)
        except ValueError as error:
            rejected += str(error).startswith(kind + ":")
    return rejected
