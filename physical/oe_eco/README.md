# Registered G3 at 48 MHz

The [layout review](../../evidence/oe-route.json) tracks the registered data and
output-enable version of Extended G3. Its RTL starts with `981e318a` and its
final functional netlist starts with `4d94f1f4`. Both identify SHA-256 digests.
The [earlier layout](../eco/README.md) is retained as a failing control for
two between-clock glitches. The two layouts have different netlists and timings.

## How the route changed

All trials used the same three SRAM locations, 8 × 4 footprint, Metal2–Metal4
signal and clock layers, 48 MHz signoff file, 250 ps clock uncertainty and
6 fF port loads. The 16.666 ns optimization target remains separate.

1. The default router still reported 181 violations after iteration 57.
   We stopped that trial during iteration 58. No final result is claimed for it.
2. Starting from the same step 45 placement, [the alternate run](reroute.tcl)
   reserved more tracks for local connections. Its first detailed pass had
   36,616 violations versus 42,780. Its last pass left 40 Metal4 shorts on
   four signals, including two clock branches. One net accounted for 37 shorts.
3. [Detouring those wires](crossings.tcl) cleared the shorts. Nine data wires
   and three clock branches still took long paths around the SRAMs.
   [Rerouting them](shorten.tcl) reduced the number of fast-corner endpoints
   below 30 ps of hold slack from 62 to 15. The worst slack went from
   −377 ps on the failing initial route to −189 ps.
4. A first diode pass retained the restricted net selection and repeated
   the same antenna errors. Starting [antenna repair](antenna.tcl) in a
   separate process added 25 diodes to 24 nets. The checker compared every
   original terminal and allowed only new one-terminal antenna loads.
5. The [final edits](repair.tcl) added two [reset guards](../oe_guard.tcl),
   seven buffers, 15 hold delays and 26 enable delays. Enable depths on
   pins 0–6 are 4, 4, 3, 3, 4, 5 and 3. In the first attempt, the Metal3
   antenna ratio on pin 4's enable path was 226.20 against a limit of 200.
   Moving the first delay closer to the source cleared this error without
   changing the logic. The post-fill and pre-fill gate netlists have
   different hashes. All functional replays below use the post-fill netlist.
6. The first pre-fill database left both supply pins on each of the 25 new
   diodes disconnected. The power grid, LVS and all ten prechecks passed.
   The fill step already produced a connected final netlist, but the earlier
   disconnected-pin count of 50 correctly blocked acceptance. The
   [supply repair](power.tcl) now connects these pins before fill. The flow
   checks that only those 50 connections change, compares the DEF geometry,
   and checks all 44 diode inputs and 88 supply pins before and after fill.
   Both runs produced identical final power-aware and functional netlists.
   The GDS, extracted SPEF and all three SDFs matched after [masking only
   date fields](../rebuild.py). Both used the same placement and signal route.

| Corner | Setup (ns) | Hold (ns) | Data before enable (ns) | Release with one clock of data hold (ns) |
|---|---:|---:|---:|---:|
| Slow | +0.3058 | +0.4728 | +1.3982 | +17.6108 |
| Typical | +8.1313 | +0.2064 | +0.8678 | +18.7174 |
| Fast | +10.1387 | +0.0362 | +0.5862 | +19.3238 |

These are static bounds at the digital macro ports with nominal wiring RC.
The 350 ps data-first screen is an engineering target. The one-clock release
bound depends on the RTL hold property. If data were free to change during
release, the worst same-edge bound would be negative. In particular the
36 ps hold slack is small. Re-extract after any wire or cell change.

The [reviewer](../oe_review.py) checks 1,000 setup paths and 1,000 hold
paths per corner and matches all six minimum slacks against the flow metrics.
Of the 1,000 fast-corner hold paths reported, four have less than 50 ps to
spare and 190 have less than 100 ps. The shortest margin is between two
bits of the group 1, lane 0 delay counter (`_64568_` to `_64571_`). The
tightest setup path goes from `sram1` to a bit of the group 1, lane 2
program counter (`_64587_`). These counts describe the reported paths only.

## Output load limits

The [load sweep](../oe_loads.py) ran 15 pairs of data and enable loads at
each of three corners with the same extracted wiring. In 39 trials with both
loads at or below 48 fF, the weakest data lead was **537.7 ps**. All 39
passed a 500 ps relative skew test. The two remaining load pairs deliberately
stress data against a lightly loaded enable.

| Data / enable | Worst data lead | Electrical violations across corners | Largest tested passing skew across all corners |
|---|---:|---:|---:|
| 6 / 6 fF, nominal | +586.2 ps | 0 | 500 ps |
| 48 / 3 fF | +537.7 ps | 0 | 500 ps |
| 192 / 3 fF | +345.6 ps | 0 | 250 ps |
| 384 / 3 fF | −110.8 ps | 7 | None |

The 192 fF point missed our 350 ps screen at the fast corner. The 384 fF
point failed at all three corners, even with zero additional skew. These
are lumped loads at digital ports. They do not specify a board capacitance
limit or measure external pad timing.

## Independent checks on the final design

- The [route checker](../verify_route.py) reads the raw GDS, LEF, netlist,
  extracted constraints, timing, precheck results, supply connections, LVS
  and antenna evidence. The KLayout DRC used here is part of the separate
  Tiny Tapeout precheck. The generic LibreLane Magic and KLayout DRC
  steps are disabled in the project configuration.
- The [SAT check](../oe_reset.py) cuts all 3,089 flip-flop outputs and
  96 SRAM bits. The enable logic has 1,530 relevant free inputs. Both
  added guards were proved transparent for binary states. Every first-edge
  enable was zero in nine new four-state starts. Before the guards all nine
  runs showed unknown enables on pins 0 and 4. The clocked safety proof
  for the RTL is [separate](../../docs/io-regression.md).
- The final gate netlist passed 568 frames in 133,693 clocks plus a separate
  firmware replay of 512 SPI packets and 130 request/acknowledge exchanges
  in 51,028 clocks. These use behavioral SRAM and zero gate delay.
- The [timed replay](../oe_waveforms.py) captured the registered pin values
  during 104,664 gate clocks and 392 status probes. It replays actual
  launch values through the clock tree, clock-to-Q, cells and wires using
  all three SDF columns at three corners. The [path sum](../oe_arrivals.py)
  independently calculates the time of each output transition from the
  same decoded SDF arcs. The two calculations agreed on 18,648 events.
  They share the SDF parser and cell assumptions.
- The 18,144 timed simulations comprise 1,008 START cases, 1,008 release
  controls, 5,040 turn-ons, 6,048 active shifts and 5,040 turn-offs. The
  minimum observed data lead was 784 ps across 1,512 turn-ons with data
  changes. The conservative STA bound above also considers combinations
  of path extremes outside that sample.

Full-chip timing simulation, pad and external multiplexer delays, signal
integrity, metastability testing, board behavior and fabricated silicon
remain outside the evidence.

## Repeatability

A [fresh checkout and physical run](../../evidence/oe-rebuild.json) of
`v2-registered-route-08` at commit `2d512434c3393086db0832ee87cf21dbbe359cb6`
reproduced this layout. Both runs used the same VM, toolchain, PDK and
Tiny Tapeout support commit. The later [four-delay experiment](../oe_margin/README.md)
is a separate physical result.

- The synthesized netlist and 16 intermediate placement databases matched
  byte for byte. The global routing guides, 29 pass counts and final report
  of 40 shorts also matched. The repair stages independently cleared them.
- All seven recorded placement and route database digests matched. The
  final ODB, DEF, LEF, functional netlist and powered netlist were identical.
- Only date fields changed in the GDS, SPEF and three SDFs. The checker
  parses the GDS records and masks only library and structure timestamps.
  It checks each SPEF and SDF for exactly one date line.
- Both builds passed the ten independent prechecks, matched all six
  worst timing slacks and showed the same load and skew limits. The
  gate and firmware workloads, all nine timed pin traces, SAT reset
  results and the pre-repair failure controls agreed.

The [comparison](../oe_rebuild.py) requires two distinct source and result
directories and rejects shared artifacts. It checks the original frozen
layout report as recorded at checkpoint 08. That report's rebuild flag
describes the evidence available at the time. The later repeatability
record is separate.

## Reproduce the checks

Use the [prepared toolchain](../README.md) and the same PDK and support commit.
Generate a fresh package on the host with `make oe-bundle`. Copy that package
and the repository separately to the Linux guest. Keep all directories
distinct and leave the source manifest intact. Use absolute paths for BASE,
WORK and REPO. Allow several gigabytes of free scratch storage.

```sh
bash "$REPO/physical/oe_eco/run.sh" "$BASE" "$WORK"
```

The script can also resume from a matching step 45 under BASE. It verifies
the source and each required input database. The fresh preparation test
regenerated the same source manifest and both Tiny Tapeout configuration
files. To reproduce the entire flow, start without a runs directory.
A different hash means the placement, connectivity or route must be
reviewed again. Avoid reusing the
coordinates with another build. For diagnosis, run
`python3 -m physical.route_markers` on any intermediate OpenROAD DRC report.

Copy the BASE and WORK directories back to a host with the simulation models
installed. Run from the repository root with those paths set on the host.

```sh
python3 -B -m physical.oe_review --replay "$BASE" "$WORK/guides" \
  "$WORK/detour" "$WORK/short" "$WORK/antenna" "$WORK/repair" \
  "$WORK/powered" "$WORK/checks"
```

The collector reopens the raw files, checks the physical chain and writes
`oe-route.json` in the checks directory. Dates, tool versions and absolute
paths can affect hashes. Review a new report before promoting it. The full
physical databases stay out of Git. `make check` validates the archived
measurements and fault controls without rerunning the physical tools.

To compare a second build, generate the bundle, run the flow and execute
the replay above from a fresh checkout of the published tag. Then run this
command in the current repository. ORIGINAL is the first BASE directory.
ORIGINAL_FINISH is the first WORK/powered/finish directory. The remaining
inputs belong to the fresh run. The checker needs the original raw files.

```sh
python3 -B -m physical.oe_rebuild "$ORIGINAL" "$ORIGINAL_FINISH" \
  "$BASE" "$WORK" "$CHECKOUT" build/oe-rebuild.json
```
