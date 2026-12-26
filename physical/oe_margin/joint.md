# Hold timing under combined stress

At checkpoint 09, four added delays cleared the hold failures seen at
300 ps of clock uncertainty and ±5% delay variation. With ±6% variation
and the same uncertainty, six endpoints failed. Adding 10 ps of uncertainty
at ±5% also broke 18 endpoints. Both cases are stress tests. The release
constraints remain 48 MHz, 250 ps, ±5% and 6 fF. All results use nominal
wiring parasitics and stop at the digital block boundary.

## How the targets changed

The [new driver](joint.py) reads the two checkpoint 09 stress logs and
checks the reports against the recorded hashes. It sorts actual fast hold
slacks and joins each D pin to its worst slow setup path. The earlier
60 ps cutoff at the ordinary settings missed the path to `_65298_`. That
register had +61.25 ps hold under the ordinary settings and −4.16 ps in
the joint stress case.

The old four cells stay in place. Each additional target receives a delay
cell except `_64560_`, where the slow setup margin before the edit was only
605 ps at the joint setting. The previous [balanced trial](README.md#comparison-before-fill)
showed why a smaller buffer works better on that SRAM path. The firmware,
first response, RTL, clock constraints and die area are unchanged.

## Trial results

| Additional targets | Cell area added (µm²) | Setup (ps) | Hold (ps) | Joint hold (ps) | Joint setup (ps) |
|---|---:|---:|---:|---:|---:|
| Checkpoint 09 reference | 0 | +304.990 | +51.252 | −12.357 | +26.818 |
| Six failing paths | 96.16 | +301.881 | +53.814 | +0.104 | +23.684 |
| 13 paths below +5 ps | 210.47 | +301.828 | +58.405 | +5.350 | +23.631 |
| 30 paths below +10 ps | 488.07 | +301.828 | +63.483 | +10.380 | +23.631 |
| Same 30 with two cells moved | 488.07 | +305.857 | +63.483 | +10.380 | +27.697 |

The [four trials](../../evidence/joint-trials.json) use independent routing
and extraction before fill. The reference is the finished checkpoint 09
layout. Setup and hold use the release settings. Joint values use 300 ps
and ±6% variation. The [selector](../joint_review.py) rejects electrical
violations, any reduction in ordinary hold slack, a setup loss above 1 ps,
or a failing corner at either stress setting. It ranks survivors by the
smaller of their worst joint setup and hold margins. Added area breaks ties.
Only the last placement met every criterion. At 310 ps with ±5% variation,
the first two trials still failed hold on 13 and six endpoints respectively.
Both 30-cell trials passed that test with 3.48 ps to spare.

## Why two placements matter

The layout with 30 added cells passed the stress tests but lost 3.16 ps of
ordinary setup slack. The limiting SRAM 1 path still ended at register
`_64587_`. Two new wires ran beside long wires on this path. The fourth
trial aimed the new output pins at the corresponding D pins from free rows
below those wires. It recovered 4.03 ps of setup slack.

| Cell | Old location (µm) | New location (µm) | Neighbor | Extracted pair coupling, before → after |
|---|---|---|---|---|
| `eco_margin64559` | 1218.72, 79.38 N | 1222.56, 60.48 FS | `_06061_` | 0.394 fF → 0 fF |
| `eco_margin65298` | 1191.84, 71.82 N | 1185.60, 56.70 N | `net18502` | 0.715 fF → 0 fF |

Both functional and powered netlists match byte for byte. Only those two
of 39,715 DEF component records differ, including one orientation change.
Rerouting can also affect other parasitics. Zero means that extraction
reported no coupling for that pair. These numbers do not establish
zero physical crosstalk or sub-picosecond accuracy on silicon.

## Results after fill

The [finished layout](../../evidence/joint-final.json) has GDS digest
`a2e255f7` and netlist digest `4b3fdd19` (SHA-256 prefixes). Each layout
has 48 clock and variation conditions from the original sweep, plus 36
from the finer sweep. Each condition checks all 3,333 setup and hold
endpoints in one corner. The table gives the worst slack across all three
corners. Failure counts refer to the limiting corner for each check.

| Clock uncertainty | Variation | Hold (ps) | Hold failures | Setup (ps) | Setup failures |
|---:|---:|---:|---:|---:|---:|
| 250 ps | ±5% | +63.48 | 0 | +305.86 | 0 |
| 310 ps | ±5% | +3.48 | 0 | +245.86 | 0 |
| 350 ps | ±5% | −36.52 | 157 | +205.86 | 0 |
| 300 ps | ±6% | +10.38 | 0 | +27.70 | 0 |
| 300 ps | ±6.05% | +10.22 | 0 | +16.29 | 0 |
| 300 ps | ±6.10% | +10.07 | 0 | +4.89 | 0 |
| 300 ps | ±6.15% | +9.46 | 0 | −6.53 | 1 |
| 300 ps | ±6.20% | +8.63 | 0 | −17.93 | 1 |

At 300 ps with ±6% variation, the worst hold slack among the six
originally failing paths is now +38.31 ps. The shortest path in the chip ends at
`_65065_/D`. Increasing variation first breaks setup from
`sram1/A_DOUT[20]` to `_64587_/D`. The tests retain that counterexample.
The sampled boundary depends on nominal wire parasitics, library models
and the applied early and late multipliers. It is not a measured yield
or clock-jitter tolerance.

All ten physical prechecks passed along with LVS, antenna and power
connectivity, including 156 supply terminals on diodes and added timing
cells. All nine cold starts had known enables after the first reset edge.
The binary reset and guard proofs passed again on the final netlist.
The 568-frame gate replay and the separate 512-packet, 130-handshake
firmware replay matched checkpoint 09. Clock and output path simulations
covered 18,144 trials and matched independent sums on all 18,648 events.

The 45 corner and load combinations retained a minimum 586.22 ps data
lead at the specified 6 fF. A 192 fF data load with a 3 fF enable load
misses the 350 ps skew target. The same test with 384 fF on data fails
electrical checks and reaches −110.79 ps of data lead. Pad, external mux
and board delays are outside these simulations.

The [second build](../../evidence/joint-repeat.json) starts from the
separately reproduced checkpoint 09 database. Both runs used the same
VM and PDK. The mask geometry, parasitics, final design files, three delay
files, 30 timing logs, gate results and all nine timed traces matched.

## Reproduction

Use the same prepared host and guest as [checkpoint 09](README.md).
BASE is the verified step 45 package. PARENT is the four-delay directory
with its pre-fill `rerouted.odb` and completed `finish` directory. RAW holds its **post-fill** uncertainty
and variation logs. Use absolute paths and a fresh OUT. Run in the guest
from the source root, with OpenSTA on PATH. Keep trial outputs separate.

```sh
set -e
python3 -B -m physical.joint_grid "$PARENT/finish" "$OUT/grid09"
for cut in 0 5 10; do
    python3 -B -m physical.oe_margin.joint "$BASE" "$PARENT" "$RAW" "$OUT/j$cut" --cutoff "$cut"
    python3 -B -m physical.oe_margin_sta "$OUT/j$cut/trial" "$OUT/j$cut/stress"
done
python3 -B -m physical.oe_margin.joint "$BASE" "$PARENT" "$RAW" "$OUT/aligned" --cutoff 10 --aligned
python3 -B -m physical.oe_margin_sta "$OUT/aligned/trial" "$OUT/aligned/stress"
```

On the host, POWERED and ANTENNA are the original checkpoint 08 power
and post-antenna stages. Copy the guest outputs before running the
comparison. The original raw timing logs are needed here too.

```sh
python3 -B -m physical.joint_review "$PARENT" "$RAW" "$OUT" "$POWERED" "$ANTENNA" build/joint
```

For this placement the selected name is `aligned`. The final checker
requires that exact selected database. New results with a different
selection or database need review. Run the following in the guest.

```sh
bash physical/oe_margin/finish_joint.sh "$BASE" "$OUT/aligned" "$OUT/candidate"
```

Back on the host, rerun SAT, cold starts, firmware and timed gate checks.

```sh
python3 -B -m physical.joint_final --replay "$POWERED" "$ANTENNA" "$PARENT" \
  "$OUT/candidate" build/joint/final.json
python3 -B -m physical.joint_check "$OUT/candidate" build/joint/final.json \
  --grid09 "$PARENT" "$OUT/grid09"
make sensor-alarms FINAL="$OUT/candidate/edit/finish/runs/wokwi/final"
```

The [single-build comparison](../joint_check.py) needs only your own fresh
output and the published JSON. It checks the raw design files against your
local report before comparing date-normalized contents and measurements
against checkpoint 10. The optional `--grid09` arguments also verify the
parent's grid against its recorded parasitics. Use this route to compare
a new reproduction without access to the original raw archive.

### Repeat from a second route

Follow [the four-delay repeat](README.md#repeating-the-four-delay-layout).
Use FRESH for its independently rebuilt checkpoint 08 WORK, and SECOND
for its checkpoint 09 REPEAT. In the guest, run from the new source root.
Use the base package from the second build.

```sh
python3 -B -m physical.oe_margin.joint "$BASE" "$SECOND/hold50" "$SECOND/stress" \
  "$OUT/redo" --cutoff 10 --aligned
python3 -B -m physical.oe_margin_sta "$OUT/redo/trial" "$OUT/redo/stress"
bash physical/oe_margin/finish_joint.sh "$BASE" "$OUT/redo" "$OUT/repeat"
```

To re-audit the archived pair, pass the first build and the second build
on the host. This specific two-run audit requires the original raw first
build and the archived parent reports from checkpoints 08 and 09. For a
fresh pair, run `joint_final --replay` and `joint_check` separately on each
build using its own inputs.

```sh
python3 -B -m physical.joint_repeat --replay "$OUT/candidate" "$OUT/repeat" \
  "$FRESH" "$SECOND" build/joint/repeat.json
```

The raw timing and gate files include run dates. The comparison strips only
the dates in the GDS, SPEF and three SDF files. It checks test counts and
results independently of runtime information in the XML and edit logs.
The [sensor test](../../docs/verification.md#sensor-alarm-bits) is an
additional replay on the final netlist shared by both builds.
