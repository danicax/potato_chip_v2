# Registered G3 timing sensitivity

[Checkpoint 10](joint.md) builds on the four-delay result below. It tests
the combined effect of clock uncertainty and delay variation.

The [checkpoint 08 stress report](../../evidence/oe-margin.json) uses
the exact extracted netlist and SPEF of the [registered layout](../oe_eco/README.md).
The release constraints remain at 48 MHz, 250 ps of clock uncertainty, 6 fF port
loads, and 0.95 early / 1.05 late delay multipliers. Stress settings below
are engineering experiments. They do not change the competition target.

## Measured limits

| Uncertainty | Fast hold slack | Hold failures | Slow setup slack | Setup failures |
|---:|---:|---:|---:|---:|
| 250 ps | +36.20 ps | 0 | +305.81 ps | 0 |
| 286 ps | +0.20 ps | 0 | +269.81 ps | 0 |
| 287 ps | −0.80 ps | 1 | +268.81 ps | 0 |
| 300 ps | −13.80 ps | 4 | +255.81 ps | 0 |
| 310 ps | −23.80 ps | 22 | +245.81 ps | 0 |
| 350 ps | −63.80 ps | 190 | +205.81 ps | 0 |
| 555 ps | −268.80 ps | 3,004 | +0.81 ps | 0 |
| 556 ps | −269.80 ps | 3,011 | −0.19 ps | 1 |

These are samples with nominal wiring RC. The values around zero locate
the failure boundary in this model. They do not establish sub-picosecond
accuracy on hardware. The first hold failure is within the group 1 lane 0
delay counter. The first setup failure runs from SRAM 1 read bit 20 to
the group 1 lane 2 program counter. Slowing the clock can help the
single-cycle setup path. It does not recover same-edge hold margin.

At 250 ps of uncertainty, changing the early/late delay variation from
±5% to ±6% left +23.85 ps hold and +77.65 ps setup. At ±7.5%, 16 slow
setup endpoints failed. At ±10%, eight fast hold and 53 slow setup
endpoints failed. The multipliers apply to delays in OpenSTA. They do
not describe a measured process distribution or predict fabrication yield.

## How to reproduce

Use the prepared Linux toolchain and a finished registered G3 layout.
Run from the source root with the OpenSTA binary on PATH. Give every run a
fresh output path. The driver reads the signoff SDC once in each process
and applies overrides in memory.

```sh
python3 -B -m physical.oe_margin_sta "$POWERED/finish" "$OUT/margin08"
```

On the host, run the checker on the copied raw directory.

```sh
python3 -B -m physical.margins "$OUT/margin08" build/oe-margin.json
```

Twelve independent OpenSTA processes each cover one PVT corner and
one delay multiplier pair. There are 48 distinct combinations of corner,
variation and uncertainty. The end of each sweep also returns to 250 ps.
The [checker](../margins.py) matches all 3,333 reported endpoints in
both setup and hold across the runs, compares worst and total negative
slack to the individual paths, and checks that every endpoint responds
to each uncertainty change. Restoring 250 ps must recover every original
path and its slack. Only the ±5% runs use the unmodified signoff derates.

## Targeted hold trials

The three trials start separately with the power-corrected pre-fill database.
The [edit](hold.tcl) freezes the placed cells and adds a delay on the D input
of each register below the chosen fast-corner cutoff. Only those signal nets
are selected for global rerouting. OpenROAD then repairs the detailed routing,
checks the grid and antenna rules, and extracts new wiring. The trials use
the same source, firmware and clock frequency as checkpoint 08.

```sh
for cutoff in 50 60; do
    bash physical/oe_margin/hold.sh "$BASE" "$POWERED" "$cutoff" "$OUT/hold$cutoff"
    python3 -B -m physical.oe_margin_sta "$OUT/hold$cutoff/trial" "$OUT/margin$cutoff"
done
python3 -B -m physical.oe_margin.balanced "$BASE" "$POWERED" "$OUT/balanced"
python3 -B -m physical.oe_margin_sta "$OUT/balanced/trial" "$OUT/margin_balanced"
```

On the host, use the checkpoint's post-antenna directory and all three trial
directories. The comparison rechecks wiring, pins, first-edge reset and
binary guard equivalence. It resolves all inputs by their measured hashes.

```sh
python3 -B -m physical.hold_compare "$POWERED" "$ANTENNA" \
  "$OUT/hold50" "$OUT/hold60" "$OUT/balanced" \
  "$OUT/margin50" "$OUT/margin60" "$OUT/margin_balanced" build/hold-comparison
```

The selection rule requires over 50 ps of nominal hold slack, no electrical
limit violations, and no more than 1 ps of lost worst setup slack. Among
qualifying trials the larger hold margin wins. Area breaks ties. These are
screening criteria for further physical checks. A pre-fill result carries
no final-layout or silicon qualification.

### Comparison before fill

| Trial | Extra cell area (µm²) | Slow setup (ps) | Fast hold (ps) | Failures at 310 ps, ±5% | Failures at 300 ps, ±6% |
|---|---:|---:|---:|---:|---:|
| Checkpoint 08 after fill, for reference | 0 | +305.814 | +36.197 | 22 | 10 |
| Four delays | 65.3184 | +304.990 | +51.251 | 18 | 6 |
| 22 delays | 359.2512 | +280.350 | +60.300 | 0 | 1 |
| 21 delays and one buffer | 357.4368 | +303.736 | +60.300 | 0 | 1 |

The [three-way comparison](../../evidence/hold-comparison.json) selected the
four-delay edit. All three trials passed the ordinary timing constraints.
The 22-delay trial introduced a new setup bottleneck on a path from SRAM 1.
Replacing the delay at register `_64560_` with a buffer recovered 23.39 ps
of setup slack. That still left a 2.08 ps loss compared with the baseline.
The stricter 1 ps screening allowance kept this trial out of the final flow.
All three trials still fail at least one endpoint when ±6% delay variation
is combined with 300 ps of uncertainty. These are deliberate stress cases.

### Checking the selected layout

Keep the pre-fill trial directory intact. In the Linux guest, copy its inputs
to a separate directory for final fill, verification and extraction.

```sh
mkdir "$OUT/postfill"
(
    cd "$OUT/postfill"
    cp "$OUT/hold50"/{hold.sh,hold.tcl,threshold-ps,rerouted.*,tt_um_lanes.*,edit.log,results.sha256} .
    sha256sum --quiet -c results.sha256
    bash "$REPO/physical/oe_eco/finish.sh" "$BASE" >finish.log 2>&1
)
bash physical/oe_eco/measure.sh "$OUT/postfill/finish" "$OUT/checks"
python3 -B -m physical.oe_margin_sta "$OUT/postfill/finish" "$OUT/postmargin"
```

On the host, compare the output of the three-way comparison with the
archived JSON before using it as the selection record. The final collector
reads that record, the original post-antenna control and a new set of raw
reports and simulations. Use the same absolute directory conventions as
in the [registered build](../oe_eco/README.md#reproduce-the-checks).

```sh
python3 -B -m physical.hold_final --replay "$POWERED" "$ANTENNA" \
  "$OUT/postfill" "$OUT/checks" "$OUT/postmargin" build/hold-final.json
```

### Post-fill result

The [final four-delay audit](../../evidence/hold-final.json) covers functional
netlist `39982ac7` and GDS `d7b49904` (SHA-256 prefixes). At the release
setting the worst setup slack was +304.990 ps and hold slack +51.252 ps.
The shortest remaining path returns from register `_65076_` to itself.
The fast corner now has zero endpoints below 50 ps and 186 below 100 ps.

| Clock uncertainty | Delay variation | Worst hold (ps) | Failing hold endpoints |
|---:|---:|---:|---:|
| 250 ps | ±5% | +51.25 | 0 |
| 300 ps | ±5% | +1.25 | 0 |
| 310 ps | ±5% | −8.75 | 18 |
| 350 ps | ±5% | −48.75 | 186 |
| 250 ps | ±6% | +37.64 | 0 |
| 300 ps | ±6% | −12.36 | 6 |

The final DRC precheck, antenna checks, both power rails, LVS and all ten
Tiny Tapeout prechecks passed. The collector also checked the 88 diode
supply terminals and all eight supply terminals on the new cells. It
rechecked 117,038 functional terminals, the reset proof and nine cold
starts. Gate replay covered 568 frames plus a separate 512-packet,
130-handshake firmware run. The firmware output matched checkpoint 08.
The timed register-to-port simulation and independent path sums agreed on
18,648 events across 18,144 cases.

At 6 fF on each port, STA gave a minimum data lead of 586.22 ps. All nine
load pairs up to 12 fF passed with at least 350 ps of added skew. At 192 fF
on data and 3 fF on enable, the worst lead dropped to 345.64 ps. At
384 fF and 3 fF it went negative, with seven electrical violations across
three corners. These stress cases do not predict the capacitance or timing
of external pads. Board and silicon measurements remain open.

### Repeating the four-delay layout

The [repeat report](../../evidence/hold-rebuild.json) starts with the
[separately rebuilt checkpoint 08 layout](../oe_eco/README.md#repeatability)
and the published delay trial at commit
`5d0c26923fc2f3b35b85a4b34269c6d052dbe905`. The edit uses the power-corrected
database from that second run. All subsequent routing, fill, extraction,
verification and replay steps run again on their own files.

The edited database and the five final design files matched byte for byte.
Only date fields changed in the mask, parasitic file and three delay files.
The 45 load and corner combinations, all 12 OpenSTA stress logs, nine timed
pin traces, gate and firmware results, reset proofs and failure controls
also matched. This measures same-tool repeatability.

Use an empty REPEAT directory, the fresh BASE and WORK from the checkpoint
08 rebuild, and a clean CHECKOUT at the trial commit. Run in that checkout
on the prepared guest. The finish step reads its current working directory.

```sh
bash physical/oe_margin/hold.sh "$BASE" "$WORK/powered" 50 "$REPEAT/hold50"
(cd "$REPEAT/hold50" && bash "$CHECKOUT/physical/oe_eco/finish.sh" "$BASE")
bash physical/oe_eco/measure.sh "$REPEAT/hold50/finish" "$REPEAT/checks"
python3 -B -m physical.oe_margin_sta "$REPEAT/hold50/finish" "$REPEAT/stress"
```

Copy the results to the host. Run the comparison in the current repository.
ORIGINAL is the first postfill directory. WORK must contain the raw output
of the separate checkpoint 08 rebuild and its gate replay. Use matching
paths for the host copy of the trial checkout and the second run.

```sh
python3 -B -m physical.hold_rebuild --replay "$ORIGINAL" "$WORK" \
  "$REPEAT" "$CHECKOUT" build/hold-rebuild.json
```
