"""End-to-end regressions on the published chip and the dual-register design.

The peer drives real pin samples. It never examines internal state. The
ordinary pin judge checks the data and the simulator checks sticky status.
"""
from argparse import ArgumentParser
from dataclasses import replace
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess

from experiments import registered_oe as oe
from physical import release, startup
from v2.bench import Wire
from v2.builder import Frame, Rules, Action, example, compile_profile
from v2.pin_judge import check as check_frame
from v2.sim import simulate, ROOT
from v2.tool import timing

PERIODS = (2, 4, 6, 8, 10, 12, 16)
RESTARTS = ("premature-start", "replace", "stop", "reset", "disable")


def need(ok, why):
    if not ok:
        raise ValueError(why)


def observe(stream):
    """Compare every OE and driven bit, and the host status query clocks."""
    original = simulate(stream)
    trial = subprocess.run([oe.rtl_exe()], input=stream, stdout=subprocess.PIPE,
                           timeout=180, check=True).stdout
    need(len(original) == len(trial) == len(stream), "partial simulation")
    for t in range(0, len(stream), 3):
        mask = original[t+1]
        if (mask != trial[t+1] or (original[t] ^ trial[t]) & mask or
                (stream[t] == 0x77 and not stream[t+1] & 128 and original[t+2] != trial[t+2])):
            raise ValueError(f"registered I/O changed visible pins or status at clock {t//3}")
    return trial


def transactions(wires):
    batch = b"".join(w.stream for w in wires)
    data = observe(batch)
    offset = 0
    for w in wires:
        frame = data[offset:offset+len(w.stream)]
        offset += len(frame)
        yield list(zip(frame[::3], frame[1::3])), frame[2::3]


def boundary_suite():
    """Include rejected timing points, independent of the builder's inequality."""
    accepted = rejected = frames = missed = clocks = 0
    signature = sha256()
    for rx in range(1, 17):
        batch = []
        for tx, filt, lsb, period in product(range(1, 9), (False, True), (False, True), PERIODS):
            f = Frame(rx_bits=rx, tx_bits=tx, lsb=lsb, falling=bool(rx & 1), select_high=bool(tx & 2),
                      open_drain=bool((tx + rx) & 1), glitch_filter=filt)
            p = example("echo", frame=f)
            # Two stable input samples for filtering. Subsequent reply bits
            # require the full round trip and one extra setup sample.
            legal = period >= ((12 if filt else 8) if tx > 1 else (4 if filt else 2))
            try:
                timing(p, period)
            except ValueError:
                need(not legal, f"valid timing refused {f} at {period}")
                rejected += 1
            else:
                need(legal, f"unsafe timing approved {f} at {period}")
                accepted += 1
            # Retain the actual missed request as a negative control. A
            # released open-drain 1 could otherwise hide a missing response.
            if not legal and not (tx == 1 and filt and period == 2):
                continue
            w = Wire(p)
            for phase, pattern in enumerate((0, 0xffff, 0x55aa, 0xaa55)):
                x = pattern & ((1 << rx) - 1)
                w.send(x, x & ((1 << tx) - 1), p.earliest_capture, phase, period=period)
            batch.append((w, legal))
            signature.update(w.stream)
            clocks += w.t
        for (w, legal), (pins, status) in zip(batch, transactions([w for w, _ in batch])):
            if legal:
                w.judge(pins, status)
                frames += len(w.transactions)
            else:
                for tr in w.transactions:
                    need(status[tr.end] == 3 and not any(mask for _, mask in pins[tr.start:tr.end+1]),
                         "missing filtered-clock control")
                    # Zero requires an observed drive in either electrical mode.
                    if tr.expected == 0 or not w.f.open_drain:
                        try:
                            check_frame(pins, tr.start, tr.captures, tr.end, tr.expected,
                                        w.f.pins[3], w.f.lsb, w.f.open_drain)
                        except ValueError as exc:
                            need(str(exc).startswith(("enable:", "wrong bit:")), "unexpected checker result")
                            missed += 1
                        else:
                            raise ValueError("judge accepted an absent reply")
    return dict(accepted=accepted, rejected=rejected, frames=frames, detected_missing=missed,
                clocks=clocks, stimulus_sha256=signature.hexdigest())


def reload_program(seed):
    return compile_profile(Frame(pins=(6, 0, 4, 2), falling=True, select_high=True),
                           Rules(matched=Action(lookup=True)), table=[i ^ seed for i in range(16)])


def image_bytes(w, raw):
    w.tick(ui=0x10)
    for b in raw:
        w.tick(ui=b, data=1)


def reload_case(cut, mode):
    """Use the old, interrupted and replacement image in one continuous simulation."""
    old, partial, new = (reload_program(n) for n in (0x12, 0x47, 0xbc))
    need(0 <= cut < len(partial.image) and mode in RESTARTS, "bad interruption")
    w = Wire(old)
    w.send(5, 5 ^ 0x12, 4)
    w.tick(ui=1)
    quiet = w.t
    image_bytes(w, partial.image[:cut])
    if mode == "premature-start":
        w.tick(ui=2)
        w.tick(n=14)
        w.send(5, 0, 4)
        probe = w.transactions.pop().end
    else:
        probe = None
        if mode == "stop":
            w.tick(ui=1)
        elif mode in ("reset", "disable"):
            w.tick(ui=0, ctl=2 if mode == "reset" else 1, n=4)
    image_bytes(w, new.image)
    w.tick(ui=2)
    boot = w.t
    w.tick(n=12)
    for x in (5, 0, 15):
        w.send(x, x ^ 0xbc, 4)
    return w, quiet, probe, boot


def reload_suite():
    cuts = len(reload_program(0).image)
    rows = []
    for mode in RESTARTS:
        cases = [reload_case(i, mode) for i in range(cuts)]
        batch = [w for w, _, _, _ in cases]
        for cut, ((w, quiet, probe, boot), (pins, status)) in enumerate(zip(cases, transactions(batch))):
            need(not any(mask for _, mask in pins[quiet:boot+12]), f"premature drive {mode} {cut}")
            if probe is not None:
                need(not status[probe] & 1, f"incomplete image started at byte {cut}")
            need(status[boot+11] == 3, f"unclean reload {mode} {cut}")
            w.judge(pins, status)
        stream = b"".join(w.stream for w in batch)
        rows.append(dict(mode=mode, cuts=cuts, frames=sum(len(w.transactions) for w in batch),
                         clocks=len(stream)//3, stimulus_sha256=sha256(stream).hexdigest()))
    return rows


def handoffs():
    """A separate wire check handles the idle-to-idle and driven-to-idle edges."""
    results = {}
    for name, source in (("startup", startup), ("release", release)):
        stream, cases = source.vectors()
        out = observe(stream)
        for case in cases:
            k = case["edge"] * 3
            mask = 1 << case["pin"] if name == "release" else 0
            need(out[k+1] == mask and out[k+4] == 0 and out[k] & mask == case["bit"] * mask,
                 "unexpected sampled pin handoff")
            if mask:
                need((out[k+3] ^ out[k]) & mask == 0, "released data changed")
        results[name] = dict(cases=len(cases), clocks=len(stream)//3,
                             stimulus_sha256=sha256(stream).hexdigest())
    return results


def interrupt_case(mode, offset, filtered):
    # Hit receive, pending SRAM response, shift, and release. Retrying
    # START without any image must never resurrect the old responder.
    f = Frame(pins=(5, 2, 3, 6), falling=True, lsb=True, glitch_filter=filtered)
    p = example("mixed", frame=f)
    w = Wire(p)
    first = w.t
    w.send(0x81, 114, 16, period=12)
    end = w.transactions.pop().end
    if offset is None:
        return end-first+1
    cut = first + offset
    del w.stream[3*cut:]
    if mode == "stop":
        w.tick(ui=1)
    else:
        w.tick(n=4, ui=0, ctl=2 if mode == "reset" else 1)
    w.tick(ui=2)
    w.tick(n=12)
    w.send(0x81, 0, 16, period=12)
    invalid = w.transactions.pop().end
    new = example("xor", frame=f)
    image_bytes(w, new.image)
    w.tick(ui=2)
    boot = w.t
    w.tick(n=12)
    w.send(0x81, 0x24, new.earliest_capture, period=12)
    return w, cut, invalid, boot


def interrupts():
    results = []
    for filt, mode in product((False, True), ("stop", "reset", "disable")):
        length = interrupt_case(mode, None, filt)
        cases = [interrupt_case(mode, i, filt) for i in range(length)]
        group = [w for w, *_ in cases]
        driven = pending = 0
        for (w, cut, invalid, boot), (pins, status) in zip(cases, transactions(group)):
            # Each transfer uses UI 77 until the interrupt itself.
            pending += bool(status[cut-1] & 4)
            data, enable = pins[cut]
            if enable:
                driven += 1
                need((pins[cut+1][0] ^ data) & enable == 0, "sampled release changed level")
            need(not any(mask for _, mask in pins[cut+1:boot+12]), "late output after forced stop")
            need(not status[invalid] & 1 and status[boot+11] == 3, "restart resurrected old image")
            tr, = w.transactions
            lat = check_frame(pins, tr.start, tr.captures, tr.end, tr.expected, 6, True)
            need(lat == 3+2*int(filt) and status[tr.end] == 3, "incorrect first reply after recovery")
        need(driven > 0 and pending > 0, "interrupts missed active or pending responses")
        raw = b"".join(w.stream for w in group)
        results.append(dict(mode=mode, filtered=filt, clocks=len(raw)//3, interrupts=length,
                            driven=driven, pending=pending, stimulus_sha256=sha256(raw).hexdigest()))
    return results


def run():
    return dict(boundaries=boundary_suite(), reloads=reload_suite(), handoffs=handoffs(), interrupts=interrupts())


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, default=oe.WORK / "regressions.json")
    args = ap.parse_args()
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(result["boundaries"], result["reloads"][0])
