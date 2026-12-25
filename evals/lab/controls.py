"""Mutation controls run before scoring any candidate."""
from evals.judges import Violation
from .contract import judge


def mutations(case):
    for flag in ("lost", "fault", "late"):
        trace = case.fixture()
        setattr(trace, flag, True)
        yield flag, trace
    trace = case.fixture()
    trace.clocks -= 1
    yield "duration", trace
    for pin, windows in case.outputs.items():
        trace = case.fixture()
        trace.drives[pin].append((case.clocks - 1, "0"))
        yield "drive-count", trace
        if windows:
            for index in sorted({0, len(windows)//2, len(windows)-1}):
                w = windows[index]
                for rule, t, v in [("drive-value", w.first, "1" if w.value != "1" else "0"),
                                   ("drive-time", w.first - 1, w.value),
                                   ("drive-time", w.last + 1, w.value)]:
                    trace = case.fixture()
                    trace.drives[pin][index] = (t, v)
                    yield rule, trace
                trace = case.fixture()
                del trace.drives[pin][index]
                yield "drive-count", trace
    trace = case.fixture()
    trace.records.append((case.clocks - 1, "bogus", 0))
    yield "host-value", trace
    if case.records:
        trace = case.fixture()
        trace.records.pop()
        yield "host-missing", trace
        first = min(case.records, key=lambda w: w.first)
        trace = case.fixture()
        _, kind, _ = trace.records[0]
        trace.records[0] = (first.first - 1, kind, trace.records[0][2])
        yield "host-time", trace
        trace = case.fixture()
        t, kind, data = trace.records[0]
        trace.records[0] = (t, kind, data ^ (1 << 30))
        yield "host-value", trace


def calibrate(case):
    for latest in (False, True):
        judge(case, case.fixture(latest))
    count = 0
    for rule, trace in mutations(case):
        try:
            judge(case, trace)
        except Violation as exc:
            if exc.rule != rule:
                raise AssertionError((case.name, rule, str(exc))) from exc
            count += 1
        else:
            raise AssertionError(f"{case.name}: accepted damaged trace ({rule})")
    return count
