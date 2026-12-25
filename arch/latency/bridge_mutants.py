"""Run with python3 -B -m arch.latency.bridge_mutants in a fresh process."""
from arch.latency import test_bridge as t
from pathlib import Path

folder = t.WORK / "mutants"
(folder / "bridges").mkdir(exist_ok=True, parents=True)
(folder / "queue_tb.sv").write_text((t.HERE / "queue_tb.sv").read_text())
pristine = t.HERE
t.HERE = folder
t.WORK = folder
inputs = list(t.vectors())
(folder / "vectors.txt").write_text("".join("%d %d %02x %d %d %02x %d\n" % p for p in inputs))
changes = (
    ("queued", "pop-while-empty", "ready && valid", "ready"),
    ("queued", "reject-full-exchange", "used == 2 && !pop", "used == 2"),
    ("queued", "overwrite-on-overflow", "if (put) begin", "if (push) begin"),
    ("queued", "flip-high-bit", "assign head = first;", "assign head = first ^ 8'h80;"),
    ("rx", "no-rx-bypass", ".BYPASS(1)", ".BYPASS(0)"),
    ("rx", "cross-ready", ".ready(grant)", ".ready(take)"),
    ("rx", "lost-sticky", "ovf | rx_drop | tx_drop", "rx_drop | tx_drop"),
    ("tx", "duplicate-direct-tx", "tx && (pending || !grant)", "tx"),
    ("tx", "gate-send", "run && (pending || tx)", "run && grant && (pending || tx)"),
    ("tx", "no-tx-overflow", "loss || rloss || tloss", "loss || rloss"),
    ("both", "lost-stall", "v0 ? head : in", "in"),
    ("both", "reset-leak", "run & (v0 | push)", "(v0 | push)"),
    ("both", "stale-overflow", "if (!run) ovf <= 1'b0;", "if (!run) ovf <= ovf === 1'b1;"),
)
with (folder / "results.log").open("w") as log:
    for name, bug, src, dst in changes:
        orig = (pristine / "bridges" / f"{name}.sv").read_text()
        assert orig.count(src) == 1
        (folder / "bridges" / f"{bug}.sv").write_text(orig.replace(src,dst))
        trace = t.simulate(bug)
        expected = list(t.reference(inputs, *t.MODES[name]))
        try:
            t.check(inputs, expected, trace)
        except ValueError as e:
            print(name, bug, "REJECTED", e)
            print(name, bug, "REJECTED", e, file=log)
        else:
            raise AssertionError(bug)
