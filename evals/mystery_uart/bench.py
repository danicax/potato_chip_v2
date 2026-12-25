"""Reproducible development trials for the unknown UART. No external packages."""

import argparse
from collections import Counter
import json
from pathlib import Path
import random

import fork_model
import shared
from handoff import simulate
from oracle import judge, oracle
from vectors import BAUDS, CLOCK, FORMATS, example, wire


def reflex(operations, pipeline=1):
    """Pin latency given two sync clocks and a reserved slot every eight clocks."""
    delays = []
    for edge in range(8):
        visible = edge+2
        issue = visible + (-visible % 8)
        delays.append(issue + 8*(operations-1) + pipeline - edge)
    return dict(operations=operations, post_issue=pipeline, by_phase=delays,
                worst_clocks=max(delays), worst_ns=round(max(delays)*1e9/CLOCK, 2))


def run(trials=10000, seed=20261215):
    rng = random.Random(seed)
    scores = {k: Counter() for k in ("shared25", "fork25", "delayed25", "shared15", "fork15")}
    widths, fit, totals = Counter(), Counter(), Counter()
    witness = {}
    peak = 0
    reserved = Counter()
    max_copy_clocks = 0
    for i in range(trials):
        speed = i % len(BAUDS)
        fmt = FORMATS[(i//len(BAUDS)) % len(FORMATS)]
        data = [rng.randrange(1 << int(fmt[0])) for _ in range(12)]
        gaps = [rng.randrange(4) for _ in data]
        phase = rng.randrange(8)
        case = wire(BAUDS[speed], fmt, data, gaps, phase)
        # A separate capacity control. Both methods receive exactly the same
        # reduced candidate list, with the transmitted speed among the three.
        indices = sorted((speed+j) % len(BAUDS) for j in range(3))
        small = dict(case, hyps=[case["hyps"][b*5+j] for b in indices for j in range(5)])
        for width, packet in ((25, case), (15, small)):
            expected = oracle(packet)
            stats = {}
            for key, actual in (("shared", shared.run(packet, stats)), ("fork", fork_model.run(packet))):
                name = key+str(width)
                status = judge(expected, actual)
                scores[name][status] += 1
                if status != "pass" and name not in witness:
                    witness[name] = dict(trial=i, reason=status, actual=actual, expected=expected, case=packet)
            if width == 25:
                final = expected["masks"][-1][1]
                assert final & (1 << (speed*5+FORMATS.index(fmt))), "oracle eliminated transmitter"
                widths[bin(final).count("1")] += 1
                out, transfer = simulate(packet)
                outcome = judge(expected, out)
                scores["delayed25"][outcome] += 1
                if outcome != "pass" and "delayed25" not in witness:
                    witness["delayed25"] = dict(trial=i, actual=out, expected=expected, case=packet)
                first = transfer["admitted"]
                if first is None:
                    fit["still_over_16"] += 1
                elif (first-16-phase)*BAUDS[speed] <= 10*CLOCK:
                    fit["within_ten_bit_times"] += 1
                else:
                    fit["later"] += 1
                if transfer["committed"] is None:
                    reserved["uncommitted"] += 1
                else:
                    reserved[str(transfer["reserved"])] += 1
                    max_copy_clocks = max(max_copy_clocks, transfer["committed"] - first)
                peak = max(peak, stats["max_pending_cursors_per_baud"])
                totals.update({k: stats[k] for k in ("group_samples", "per_hypothesis_samples")})
    return dict(clock_hz=CLOCK, bauds=BAUDS, formats=FORMATS, trials=trials, seed=seed,
                characters=12, scores=scores, first_failure=witness,
                surviving_set_sizes=dict(sorted(widths.items())), fits_16=fit,
                delayed_reservations=reserved, longest_copy_clocks=max_copy_clocks,
                logical_observations_25=totals, peak_pending_cursors_per_baud=peak,
                reflex_assumptions=[reflex(1), reflex(2), reflex(3)],
                examples=[dict(case=example(gap), result=oracle(example(gap))) for gap in (0, 1)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.trials <= 0:
        parser.error("trials must be positive")
    row = run(args.trials, args.seed)
    if args.out:
        args.out.write_text(json.dumps(row, indent=2)+"\n")
    print(json.dumps({k: v for k, v in row.items() if k not in ("examples", "first_failure")}, indent=2))
    for name, results in row["scores"].items():
        expected = "overflow" if name == "fork25" else "pass"
        if results != {expected: args.trials}:
            raise SystemExit(f"Unexpected result on {name}")
