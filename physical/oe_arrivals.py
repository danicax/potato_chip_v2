"""Cross-check the timed simulator against sums of individual SDF path delays.

The registered design has no logic reconvergence between each launch flop
and its output. Every changed bit must have exactly one transition. Clock
buffers see a rising edge even when the resulting data transition falls.
"""

from physical import oe_waveforms as wave, release
from v2.physical import digest

check = wave.check


def arrivals(gates, links, arcs):
    def delay(node, edge):
        total = links[node][1][edge]
        while node != "clk":
            _, inst, output, inputs = gates[node]
            (pin, condition, pair), = arcs[inst]
            check(not condition and list(inputs) == [pin], "conditional or multiple timing arcs")
            total += pair[edge]
            if output == "Q":
                check(pin == "CLK", "non-clock launch")
                edge = 0
            wire = inst + "." + pin
            node = inputs[pin]
            src = "clk" if node == "clk" else ".".join(gates[node][1:3])
            check(links[wire][0] == src, "unexpected SDF source")
            total += links[wire][1][edge]
        return total

    return {port: [delay(port, rise_fall) for rise_fall in (0, 1)] for port in wave.OUTPUTS}


def expected(cases, times):
    result = []
    for case in cases:
        before, after = case["before_pins"], case["after_pins"]
        changes = {}
        for bus in (0, 1):
            for i in range(7):
                mask = 1 << i
                if (before[bus] ^ after[bus]) & mask:
                    t = times[wave.OUTPUTS[bus*7+i]][int(not (after[bus] & mask))]
                    changes.setdefault(t, [0, 0])[bus] |= mask
        data, oe = before
        trace = []
        for t, (d, e) in sorted(changes.items()):
            data ^= d
            oe ^= e
            trace.append((t, data, oe))
        result.append(trace)
    return result


def verify(row, times):
    check(set(times) == set(wave.OUTPUTS) and all(len(edges) == 2 and
          all(type(t) is int and 0 < t < 20833 for t in edges) for edges in times.values()),
          "missing path delays")
    # Also bound edge polarities independently of their frequency in test traffic.
    gaps = [times[f"uio_oe[{i}]"][0] - max(times[f"uio_out[{i}]"]) for i in range(7)]
    off = [times[f"uio_oe[{i}]"][1] for i in range(7)]
    check(min(gaps) > 0 and min(gaps) <= row["minimum_gap_ps"]
          and (min(off), max(off)) == (row["first_disable_ps"], row["last_disable_ps"]),
          "analytical path disagrees with simulator")


def audit(final, work, measurement):
    gates, regs, _ = wave.structure(final/"nl/tt_um_lanes.nl.v")
    cases = wave.oe.read(work/"cases.json")
    stream, expected_cases, probes = wave.vectors()
    check(wave.coverage(stream, expected_cases, probes) == measurement["coverage"] and
          len(cases) == len(expected_cases) and digest(work/"out") == measurement["capture_sha256"],
          "unrelated pin capture")
    samples = (work/"out").read_text().splitlines()
    check(len(samples)*3 == len(stream), "truncated pin capture")
    for case, stimulus in zip(cases, expected_cases):
        check(all(case[k] == v for k, v in stimulus.items()), "wrong pin stimulus")
        for offset, side in enumerate(("before", "after")):
            state, data, enable, _ = samples[case["edge"]+offset].split()
            check(state == case[side] == data[-7:]+enable[-7:] and
                  case[side+"_pins"] == [int(data, 2), int(enable, 2)], "wrong sampled gate state")
    launch = "".join(c["before"]+" "+c["after"]+"\n" for c in cases)
    results = []
    for row in measurement["rows"]:
        c, column = row["corner"], row["column"]
        path, = (final/"sdf"/("nom_"+c)).glob("*.sdf")
        events = work/f"{c}_{column}"/"events.log"
        check(digest(path) == row["sdf_sha256"] and digest(events) == row["trace_sha256"],
              "stale timing input")
        links, arcs = release.timing(path, gates, column)
        source, vectors = events.parent/"cone.sv", events.parent/"launch.txt"
        check(digest(source) == row["source_sha256"] and digest(vectors) == measurement["launch_sha256"]
              and vectors.read_text() == launch and source.read_text() == wave.source(gates, regs, links, arcs, cases),
              "wrong delay model or launch sequence")
        times = arrivals(gates, links, arcs)
        traces = expected(cases, times)
        lines = [f"E {i} {t} {d:07b} {e:07b}" for i, trace in enumerate(traces) for t, d, e in trace]
        check(events.read_text().splitlines() == lines + ["DONE"], "wrong event or transition time")
        check(all(row[k] == v for k, v in wave.analyze(cases, traces).items()), "wrong timing summary")
        verify(row, times)
        results.append(times)
    return results
