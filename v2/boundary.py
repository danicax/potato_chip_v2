"""Run the board-boundary suite. Keep checkpoint and candidate evidence distinct."""
from argparse import ArgumentParser
from hashlib import sha256

from experiments import loader_guard as guard, registered_oe as oe
from v2 import boundary_spi, boundary_bus, cdc_audit, loader_trials
from v2.physical import ROOT, digest

WORK = boundary_bus.WORK
ARCHIVE = ROOT / "evidence/boundary.json"
check = oe.require


def inputs():
    files = ("v2/boundary.py", "v2/boundary_bus.py", "v2/boundary_spi.py", "v2/bounded_i2c.py",
             "v2/cdc_audit.py", "v2/loader_trials.py", "experiments/loader_guard.py",
             "experiments/loader_guard.svh", "formal/loader_guard.svh", "formal/integrated.svh",
             "formal/integrated.py", "chip/host.py", "chip/asm.py", "tests/live_pins.cpp",
             "tests/pins.cpp", "v2/spi_modes.py", "v2/fast_profiles.py", "v2/pin_judge.py",
             "v2/bench.py", "v2/builder.py", "evals/pins.py", "evals/real/play.py",
             "evals/real/swd/judge.py", "evals/real/swd/solution.py", "evals/real/i2c/judge.py",
             "evals/real/i2c/solution.py", "pulse/rtl/sram_256x32_sim.v", "evidence/joint-final.json")
    return dict(reference=sha256(oe.design().encode()).hexdigest(),
                candidate=sha256(guard.design().encode()).hexdigest(),
                sources={f: digest(ROOT / f) for f in files})


def validate(r):
    check(r["inputs"] == inputs() and r["clock_hz"] == 48000000, "stale inputs")
    route = oe.read(ROOT / "evidence/joint-final.json")
    check(r["inputs"]["reference"] == route["windows"]["variant"]["rtl_sha256"]
          and r["inputs"]["candidate"] != r["inputs"]["reference"], "wrong design")
    for name in ("reference", "candidate"):
        c = r["cdc"][name]
        check((c["protocol_chains"], c["strobe_chains"], c["stages"]) == (7, 1, 2), "sampler count")
    bus = r["bus"]
    check([bus[k]["passed"] for k in ("i2c", "bounded", "swd")] == [45,45,7], "reactive coverage")
    for k in ("i2c", "bounded"):
        stalls = bus[k]["stalls"]
        check([s["slot"] for s in stalls] == [2,9,37] and all(s["retry"] == 166 for s in stalls),
              "failed retries")
        for s in stalls:
            check((s["timeout"] and 1152 <= s["clocks"] <= 1500) if k == "bounded"
                  else (not s["timeout"] and s["clocks"] >= 100000), "stall outcome")
    check([s["meets_1000ns"] for s in bus["rise"]] == [True, True, False] and
          all(s["host_after_stop"] > 0 for s in bus["rise"]), "RC sensitivity")
    rows = r["spi"]["rows"]
    check(len(rows) == 96 and {(x["period"],x["mode"],x["mask"]) for x in rows} ==
          {(p,m,k) for p in (6,8,10) for m in range(4) for k in range(8)}, "SPI coverage")
    for x in rows:
        check(x["trials"] == x["status_ok"] == 256, "SPI status")
        if x["period"] == 10 or not x["mask"]:
            check(not x["wrong"] and not x["errors"], "nominal or ten-clock failure")
        if x["mask"] == 2:
            if x["period"] == 6:
                check(x["wrong"] == 256, "lost phase-sensitive counterexample")
            elif x["period"] == 8:
                check(x["wrong"] == 0 and x["errors"] == {"setup":254}, "lost setup control")
    budgets = r["spi"]["budgets"]
    check([(b["period"], b["mode"]) for b in budgets] == [(p,m) for p in (8,10) for m in range(4)]
          and all(b["residual_ns"]["10"] > 0 and
                  (b["residual_ns"]["20"] < 0) == (b["period"] == 8) for b in budgets), "budget control")
    g = r["loader"]
    check(g["candidate_sha256"] == r["inputs"]["candidate"] and g["silent_control"] == [183,182,183]
          and [x["bit_flips"] for x in g["images"]] == [416,696,4424]
          and g["images"][2]["image_sha256"] == bus["bounded"]["image_sha256"]
          and g["checksum_flips"] == 16 and g["truncated"] == 52 and g["malformed"] == 4
          and g["interruptions"] == 114 and g["strobe_corruption_recovered"], "loader coverage")
    proof = r["guard_proof"]
    check(proof["assertions"] == 10 and proof["induction"] and proof["bypass_rejected"], "guard proof")


def run():
    WORK.mkdir(exist_ok=True, parents=True)
    report = WORK / "boundary.json"
    oe.save(report, {"complete":False})
    record = dict(inputs=inputs(), clock_hz=48000000,
                  cdc={k: cdc_audit.run(src,k) for k,src in
                       (("reference",oe.design()), ("candidate",guard.design()))},
                  loader=loader_trials.run(), guard_proof=guard.proof(),
                  spi=boundary_spi.run(), bus=boundary_bus.run())
    validate(record)
    oe.save(report, record)
    return record


if __name__ == "__main__":
    args = ArgumentParser(description=__doc__)
    args.add_argument("--check", action="store_true", help="require identical archived results")
    options = args.parse_args()
    result = run()
    if options.check:
        check(result == oe.read(ARCHIVE), "changed evidence, inspect build/boundary/boundary.json")
    print("24,576 SPI frames, 97 reactive cases, six stalls, two sampler audits and CRC guard passed")
