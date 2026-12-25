# Pin failures and the registered G3 layout

**Registered G3 passed the two routed regressions.** The earlier layout produced 152 unexpected enables at START and 168 data dips on release. The [new route](../physical/oe_eco/README.md) had zero of either in 1,008 timed trials per test. The sampled and static margins are measured at the digital block ports. Board timing remains open.

## Bugs to keep covered

| Trigger | What the peer or delay model observed | Protection |
|---|---|---|
| One-bit reply, filter enabled, two clocks per bit | All 128 deliberately too-fast frames left the pins undriven while status stayed at 03. A missing reply was externally distinguishable in 96 frames. The other 32 expected a released open-drain one. | Require two stable samples per half-period with filtering. A one-bit answer still needs a recognizable request. |
| The initial firmware enable mask includes the reply pin | Both endpoint samples were high impedance. The [routed replay](../evidence/startup.json) found 152 brief enables in 1,008 delay trials on pins 2–6, peaking at 1,042 ps. | Reject overlapping preloads when checking the image. In the new RTL, mask the reply enable at the input to its register on START. |
| One stored timing byte differs from the compiler report | A shortened watchdog gave status 23. A zero firmware wait budget or a change from one scheduled lane to four gave 4B. The peer saw no reply in all three cases. | Cross-check the schedule, budget and watchdog before accepting the timing estimate. Each test also sends the original image and verifies the expected reply. |
| STOP, reset or disable during a high reply | The earlier [forced-release test](../physical/release.md) saw 168 data dips in 1,008 delay trials, peaking at 965 ps. | Register data and enable separately, retain the driven data through release and rerun both hazard tests after routing. |

The timing tool validates the compiler's header and timing metadata. It cannot certify arbitrary edited firmware. A host that sends raw images can bypass these checks. The checked builder leaves the initial enables clear.

The [START replay](../physical/startup.py) uses seven pin mappings, two initial values, push-pull and open-drain modes, both preload choices, and START and STOP. It captures launch states on the full repaired netlist and replays the clock and output cones at three process corners and three SDF delay columns. Pulses appeared only on START with the conflicting enable set. These are repeated digital simulations of 112 transitions. The counts do not estimate a probability of failure in silicon. There is no analog pad or board model.

## What runs on each change

`make check` executes [the pin suite](../v2/io_regression.py) on both the published Extended G3 RTL and the [registered data and enable candidate](../experiments/registered_oe.py). It compares enables, actively driven bits and status queries, then checks the peer-visible results independently. Each design runs 2,595,750 clocks in this suite, plus the separate corrupted-header controls.

- **Timing boundaries.** Test 128 width pairs, both bit orders, both filter settings and seven periods. Of 3,584 combinations, 1,760 are admitted and 1,824 rejected. Each admitted combination runs four patterns at different phases, for 7,040 frames per design.
- **Interrupted loads.** Cut a table image at each of 87 byte boundaries. Try premature START, direct replacement, STOP, reset and disable. The partial program must stay silent and the next program must return the new table values.
- **Live recovery.** Interrupt a mixed firmware transaction at each of 216 clocks with STOP, reset or disable, with filtering on and off. Of 1,296 cases, 606 hit an active drive and 30 hit a pending response. Restart without reload must stay silent. Reloaded XOR must answer in three clocks, or five with filtering.
- **Handoffs.** Replay 112 startup and 112 release transitions. Clocked checks cover the endpoints. The routed delay checks are separate because a short pulse can fit between endpoints.

The default check also audits the archived reports against source hashes, controls and coverage totals. The longer runs below rebuild those reports.

## Registered outputs and layout choice

The candidate adds seven enable flip-flops to the earlier data-only experiment. Firmware retains its own requested enables. On START, the port bank applies the saved settings to unowned pins and leaves the reply pin off. While running, it selects the next shifter bit and open-drain enable before the edge. All 14 data and enable outputs come from separate flip-flops in the base map.

Seven integrated assertions passed temporal induction. They cover the six [original safety properties](../formal/integrated.svh) and equality of the full enable bus to the prior clocked contract. The first edge requires reset. The three SRAM read ports are unconstrained. A deliberately broken clear path fails. The proof cannot rule out between-edge glitches.

The [application replay](../evidence/oe-applications.json) checked 9,159,641 clocks and 2,234,284 host reads using the same 327 hashed traces as the published G3 build. It passed 209 required cases, 104 optional cases and seven explicit-alarm cases. Seven contradictory original cases still fail their peer expectations and carry no credit. The driver rejected corrupted host, enable, data, diagnostic and truncated streams.

The [mapped comparison](../evidence/registered-oe.json) uses three corners, an ideal clock and a nominal 6 fF output load. Splitting six SRAM write masks across 24 buffers cleared all 32 reported electrical violations per corner. The sweep then delays enable relative to data.

| Enable delay cells per pin | Worst data-before-enable margin | Added logic area including mask buffers |
|---:|---:|---:|
| 0 | −96.4 ps | 348.4 µm² |
| 1 | +185.4 ps | 462.7 µm² |
| 2 | +415.1 ps | 577.0 µm² |
| 3 | +644.9 ps | 691.3 µm² |

I used 350 ps as a screening target because the previous route offered about 349 ps at nominal load. This is an engineering assumption, independent of the competition rules. Two delays per pin are the smallest tested option that clears that target. Total mapped logic area is 347,766 µm², about 0.037% above the published Extended G3 map. The connectivity check preserved 86,402 terminals after collapsing inserted buffers and delays.

The base and selected maps each passed 568 zero-delay protocol frames. The selected map also passed 224 sampled handoffs. All variants have +7.408 ns worst setup and **−0.632 ns worst hold** before layout. Hold must close after placement and routing. Recheck the structure after synthesis, since the trial buffers and delays are netlist edits and a fresh RTL synthesis can change them.

## Cold-start test on the actual floorplan

Tiny Tapeout synthesis and floorplanning produced a different gate map from the standalone area comparison. On this map, the first reset edge left unknown simulated enables on pins 0 and 4. The second edge cleared them. The [reset proof](../physical/oe_reset.py) cuts all 3,089 flop outputs and 96 SRAM data bits, then extracts the combinational paths to the seven enable inputs. With 1,530 independent inputs to the extracted logic it proved all seven inputs low on reset or disable. The first-edge X is a consequence of four-state simulation of the factored logic. No binary counterexample was found.

The [floorplan test](../physical/oe_preflight.py) adds a redundant condition on the two affected D inputs. It proves the added gates transparent for every binary state, then matches 110,468 functional terminals. All nine cold starts pass the original first-edge requirement on this trial. Unknown data while a pin is disabled is allowed. Unknown enables after the reset edge are rejected.

The same test replays 2,016 transitions from 104,664 clocks of gate traffic. For calibration, assign synthetic delays with data arriving 330 ps before enable. Delaying only data pin 0 by an additional 400 ps must expose exactly 24 early enables. These assigned delays test the checker itself. Final timing uses the routed SDF files.

Build a fresh source package with `make oe-bundle`, harden it on the prepared IHP guest, then run `make oe-preflight FLOORPLAN="$ROUTE/runs/wokwi/13-openroad-floorplan/tt_um_lanes.nl.v"` on the host. The preflight guard placement is tied to the exact step 13 netlist. Never apply it directly to routed wires.

## Reproduce the runs

From the V2 root with the [simulation tools](../README.md#reproduce) installed, run

```sh
make check
make io-proof io-regression
make io-apps
# With an existing make lab run, reuse its hash-checked vectors instead.
python3 -B -m experiments.oe_apps --reuse
```

`make verify` and `make cycle` generate the vectors once through `make lab` and replay them on the candidate. The new application report is written under `build/registered-oe/applications/`.

With the [IHP libraries and repaired route](../physical/README.md) available, run

```sh
make startup FINAL="$REPAIRED/runs/wokwi/final"
make io-map
```

Copy the new `timing` and `sweep` directories from `build/registered-oe/` into a fresh directory on the prepared Linux guest. Use a shell with OpenSTA on PATH and the same IHP PDK as the published map. Start without old `timing.json` or `windows*` results. In their parent directory run

```sh
(cd timing && bash sta.sh && python3 -B pin_windows.py . windows --mapped registered-oe-g3)
(
  cd sweep || exit 1
  bash sta.sh || exit 1
  for n in oe-0 oe-1 oe-2 oe-3
  do
    python3 -B pin_windows.py . "windows-$n" --mapped "$n" || exit 1
  done
)
```

Copy each `timing.json` and `windows*/windows.json` back to its corresponding host directory. Run `make io-gates io-collect` to check the selection and produce `build/registered-oe/registered-oe.json`. The startup and release scripts use the prior layout's register names and cone structure. Use the [registered route procedure](../physical/oe_eco/README.md) to check the new design with its own launch registers and delays.
