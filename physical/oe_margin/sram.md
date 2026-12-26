# Shortening the SRAM path

[Checkpoint 10](joint.md) meets 48 MHz. With the same board-independent
I/O budgets, 250 ps clock uncertainty and ±5% delay variation, the first
higher rate tested, 49 MHz, misses setup at nine endpoints. The measured
worst slack drops from +305.86 ps to −118.94 ps. The [clock sweep](../../evidence/sram-clock-10.json)
uses a disposable copy of the constraints at each frequency and retains
the extracted wiring, load, netlist and cell libraries. It measures
static timing only. The firmware continues to assume 48 MHz.

## Which wires matter?

Of the 1,000 paths in the slow setup report, 47 have less than 1 ns
to spare. They all start at SRAM 1 read bit 20 or 24. All 47 cross two
chains of five buffers that take a long detour away from the memory.
The [placement script](shorten.py) moves the outbound chain, the return
chain or both into the channel between SRAMs 1 and 2. It freezes the
remaining cells, reroutes the affected nets and extracts fresh wiring
parasitics. Each comparison requires identical functional and powered
netlists and checks exactly which cells moved.

The [three trials](../../evidence/sram-trials.json) are measured before fill.
The reported capacitances sum the six extracted net totals for each
chain. They do not measure energy or total chip power. The [dashboard](../../docs/report.html)
shows both directions separately and reports the worst path to each
timing limit, which can change after a move.

| Buffers moved | Setup at 48 MHz | Hold at 48 MHz | Setup at 300 ps / ±7.5% | Hold at 300 ps / ±7.5% |
|---|---:|---:|---:|---:|
| None | +305.86 ps | +63.48 ps | −314.52 ps | −13.02 ps |
| Five outbound | +1,411.80 ps | +63.48 ps | +815.34 ps | −13.16 ps |
| Five return | +1,279.08 ps | +63.48 ps | +681.86 ps | −13.16 ps |
| All ten | +1,411.99 ps | +63.48 ps | +815.54 ps | −13.16 ps |

All three placements removed the 21 setup failures in the stress test.
Each left six hold failures. None passed the placement-only screen.
Moving all ten buffers reduced the combined capacitance of the two
chains from 514.52 fF to 141.50 fF. The additional setup gain over
the outbound move alone was under 0.2 ps. A different path from
SRAM 1 bit 18 now limits setup.

## What qualifies for another trial?

A placement must improve release setup, preserve release hold, pass the
310 ps / ±5% and 300 ps / ±6% tests, and clear setup at 300 ps / ±7.5%.
It must also pass electrical checks. A placement alone must preserve
the old worst hold slack at that last stress point.

A second field, `repair_seed`, identifies a starting point for a delay
experiment. If every placement fails the last hold comparison, an
experiment may use a placement with up to 1 ps additional hold deficit
at that stress point and no more hold failures per corner. This
distinction keeps the failure visible. Any replacement for checkpoint
10 still needs positive setup and hold in the new stress test and
a complete post-fill review.

## Delay experiment

The [next trial](../../evidence/sram-protection.json) started from the
ten-buffer move. At 300 ps and ±7.5%, twelve D inputs had less than 3 ps
of hold slack, including the six failures. Each had at least 3.69 ns
of setup margin. Twelve delay cells added 195.96 µm². They cleared all
six failures and left +3.99 ps worst hold and +810.73 ps worst setup
under stress. Ordinary setup improved to +1,407.29 ps relative to
checkpoint 10, but fell 4.695 ps relative to the ten-buffer move.

The pre-fill screen allowed at most 1 ps of setup loss from adding
delays. The experiment missed that criterion, so it stops here.
No new final layout, fabrication or frequency qualification is implied.

## Reproduction

Use the [checkpoint 10 environment](joint.md#reproduction). Set BASE to
the verified step 45 package and PARENT to the checkpoint 10 candidate's
`edit` directory containing the successful pre-fill database and the
`finish` directory. Set OUT to a fresh absolute path. Run the following
commands in the guest from the source root with OpenSTA on PATH.

```sh
set -e
mkdir -p "$OUT"
python3 -B -m physical.sram_clock "$PARENT/finish" "$OUT/baselineclock"
for name in down up both; do
    python3 -B -m physical.oe_margin.shorten "$BASE" "$PARENT" "$OUT/$name" --trial "$name"
    python3 -B -m physical.oe_margin_sta "$OUT/$name/trial" "$OUT/$name/stress"
done
```

Copy OUT to the host and point PARENT at the same archived parent used
for the trials. The checks match the raw input hashes, including the
timestamped reference SPEF and timing report.

```sh
python3 -B -m physical.sram_trials "$PARENT" "$OUT" build/sram/trials.json
python3 -B - "$OUT/baselineclock" <<'PY'
import sys
from pathlib import Path
from experiments import registered_oe as oe
from physical import sram_clock
from v2.report import read
result = sram_clock.collect(Path(sys.argv[1]), read("joint-final")["stress"])
oe.save(Path("build/sram/clock.json"), result)
PY
python3 -B -m unittest tests.test_sram_trials
```

To reproduce the rejected delay experiment, make the checked
`evidence/sram-trials.json` available in the guest. Use the exact
ten-buffer database and stress logs that match that report.

```sh
python3 -B -m physical.oe_margin.sram_guard "$BASE" "$OUT/both" "$OUT/guard"
python3 -B -m physical.oe_margin_sta "$OUT/guard/trial" "$OUT/guard/stress"
```

After copying the results to the host, use the original powered and
antenna-corrected checkpoint 08 stages to check the netlist changes.

```sh
python3 -B -m physical.sram_protect "$OUT/both" "$OUT/guard" "$POWERED" "$ANTENNA" build/sram/protection
python3 -B -m unittest tests.test_sram_protect
```
