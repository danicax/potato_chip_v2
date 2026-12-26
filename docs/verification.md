# Verification record

The comparison uses a frozen S13 workload and an integrated V2 top. A successful regression means the recorded conditions passed. It does not imply arbitrary firmware safety, absence of metastability, analog tolerance, or post-fabrication operation.

| Check | Results | Limits |
|---|---|---|
| [Mixed dispatch](../tests/test_io_regression.py) | All 256 commands at four scheduling phases on both RTLs. With one uninterrupted program, local XOR replies took three clocks and firmware lookup replies took seven to ten. | Digital first-bit latency with four lanes and a 12-clock capture gap. |
| [SRAM path](../physical/oe_margin/sram.md) | A 27-run clock sweep on checkpoint 10 and three new placements at 48 MHz. The original first misses setup at 49 MHz in this sweep. | The placements use extracted wiring before fill. No change to the clock target. |
| [Checkpoint 10](../physical/oe_margin/joint.md) | Four physical trials. The selected placement passes at 300 ps with ±6% variation and 310 ps with ±5%. Worst release slack is +305.86 ps setup and +63.48 ps hold. | At 300 ps uncertainty, the first sampled setup failure is at ±6.15%. |
| [Checkpoint 10 repeat](../evidence/joint-repeat.json) | Both runs passed ten prechecks, power connectivity, LVS and antenna checks. All 30 timing logs and nine timed pin traces matched. | Same VM, tools and PDK. The second edit started with the separately rebuilt checkpoint 09 database. |
| [Alarm settings](#sensor-alarm-bits) | 56 live bus cases, 168 status reads and 392 wrong expectations checked. | Explicit flags. Seven original failures remain in the frozen results. |
| [Registered G3 layout](../physical/oe_eco/README.md) | Ten Tiny Tapeout prechecks, separate power connectivity, LVS and antenna checks. Setup +306 ps and hold +36 ps at worst. | Three PVT corners with nominal RC. |
| [Checkpoint 08 rebuild](../evidence/oe-rebuild.json) | A fresh checkout reproduced all 16 placement stages, 29 routing-pass counts, the gate netlists, layout and all nine timed traces. | Same VM and PDK. Dates are excluded from GDS, SPEF and SDF comparisons. |
| [Clock stress](../evidence/oe-margin.json) | 3,333 setup and hold endpoints per condition. The first sampled hold failure occurs at 287 ps uncertainty, the first setup failure at 556 ps. | 48 combinations across three corners. The release uses 250 ps and ±5% delay variation. |
| [Three hold repairs](../evidence/hold-comparison.json) | Four added delays kept setup within 1 ps of the baseline. Both 22-cell variants lost more setup slack. | Same RTL and fixed placement. Selection used extracted wiring before fill. |
| [Four-delay final layout](../evidence/hold-final.json) | Setup +304.99 ps and hold +51.25 ps at worst. Ten prechecks, fresh gate replay and independent path sums passed. | Timing at 300 ps passes with ±5% variation and fails with ±6%. |
| [Four-delay rebuild](../evidence/hold-rebuild.json) | Both physical runs matched, including all 12 OpenSTA stress logs and nine timed traces. | Same VM and PDK. The repeat started with the independently rebuilt checkpoint 08 database. |
| [Registered pin timing](../evidence/oe-route.json) | Zero unexpected pulses across 18,144 timed trials. An analytical sum matched all 18,648 simulated output events. | Each timing trial covers the clock tree and output paths. The full chip gate replay uses zero delays. |
| [Registered cold starts](../physical/oe_reset.py) | All nine first edges clear after adding two equivalent guards. Gate-level SAT proof over 1,530 independent binary inputs. | Synchronous reset. Four-state uncertainty before the first clock is allowed. |
| [Registered output load limits](../physical/oe_eco/README.md#output-load-limits) | All 39 trials with loads up to 48 fF cleared 500 ps of relative skew. | With a 3 fF enable load, 192 fF of data load missed the 350 ps target and 384 fF failed at all three corners. These are digital port loads. |
| [Fast firmware profiles](firmware-profiles.md) | Both G3 designs passed 4,096 fixed-period SPI frames and 61,440 abort/retry pairs apiece. Two request/acknowledge images passed 513 consecutive transactions each. | The six-clock profile requires synchronous timing without pauses. The four-sample ACK filter rejects isolated pulses up to three clocks. |
| [Cold reset preflight](../evidence/oe-preflight.json) | Nine four-state starts showed ambiguous enables at the first edge in the initial floorplan netlist. Two redundant gates removed all nine. The SAT solver proved the same binary outputs for all inputs. | The original observed X values were simulation ambiguity. These checks use the floorplan and synthetic delay controls. |
| [I/O regressions](io-regression.md) | 2,595,750 clocks on each RTL design. 7,040 admitted frames, 435 interrupted image loads, 1,296 in-flight interruptions and 224 handoffs. | `make check` reruns both designs. A too-fast filtered peer supplies the negative control. |
| [START timing](../evidence/startup.json) | 152 unintended enable pulses in 1,008 routed delay replays. Peak width 1,042 ps. | All hits required a conflicting firmware preload. The replay uses the prior layout. |
| [Registered data and enables](../evidence/registered-oe.json) | Seven integrated assertions proved by induction. 568 frames on each of two maps plus 224 handoffs on the selected one. | Zero-delay gates, behavioral SRAM. Hold slack remains negative before layout. |
| [Candidate application replay](../evidence/oe-applications.json) | The new RTL matches every clock and host read of all 327 reference traces. Five damaged streams rejected. | Seven ambiguous reference cases still fail the peer judge. |
| [Application replay](../evidence/qualification.json) | 209 mandatory passes, 104 optional passes, 7 explicit-alarm passes. The three-group build checked 9,159,641 clocks and 2,234,284 reads. | Seven contradictory original alarm cases remain separate. The hardware runs in V1 compatibility mode. |
| [Matched V1/V2 pins](../evidence/baseline.json) | Both the byte XOR and the one-bit strobe measured three clocks on V2, four on early-decision V1 and six on ordinary V1. | Both use similar clocked signaling. [SPI](../evidence/spi.json) tests all four modes. A separate [handshake](../evidence/handshake.json) comparison exposes a false serial abort on the routed design. |
| [Reaction sweep](../evidence/turnaround.json) | 24,104 frames across four architectures. Extended and Mirror each pass 5,120 four-clock transactions on five local programs. | Mixed firmware lookups take as many as ten clocks. The deadline applies to the first reply bit. |
| [After-freeze challenge](../evidence/challenge.json) | Eight independent command vectors, 512 varying frame trials and 84 mapped-gate frames over 15,252 clocks. | Behavioral SRAM, zero-delay gate simulation and whole-clock wire delay experiments. |
| [Host contention](../evidence/host.json) | 68 schedules on each chip. With a write on every clock 5–25, the fifth record is lost at clock 25. Freeing clock 24 for a pop avoids loss. | A single bus schedule is used for both scoring and simulation. The earlier prototype runner that combined simultaneous reads and writes is excluded. |
| [Integrated proofs](../evidence/integrated.json) | Six clock-edge safety properties proved by temporal induction on each complete top-level RTL design. A stuck enable failed on both. | The first edge requires reset. Arbitrary SRAM reads leave memory behavior outside the proof. |
| [Registered reply](../evidence/registered.json) | Four additional invariants proved under a static profile. All seven data pins connect to flip-flops in the map. 568 frames and 112 sampled releases passed. | No placement yet. The pre-layout map has negative hold slack and 16 slew violations per corner. |
| [Earlier forced release](../physical/release.md) | 168 pulses in 1,008 timed replays of the routed design. The longest lasted 965 ps. | The output-cone model covers 112 transitions and nine delay selections without a pad or board model. |
| [Fresh build](../physical/rebuild.md) | A clean checkout recreated 12 intermediate databases, the repair and its counterexample. | Same VM, tool versions and PDK. |
| [Formal checks](../formal/README.md) | Seven bounded properties, each detecting a corresponding deliberate mutation. | Depth 12–62 clocks on the reaction unit. No unbounded proof of the entire processor. |
| [Physical](../physical/README.md) | 15 full-chip maps, 45 timing corners, 336 launch-path checks. | The three-group Extended map has +7.799 ns worst setup and −0.687 ns worst hold. Conservative fast-path turn-on slack reaches −0.365 ns. These are pre-route estimates. |
| [Earlier Extended layouts](../evidence/route.json) | The repaired route meets 48 MHz across all three corners, with 0.090 ns setup and 0.038 ns hold slack at worst. Both netlists passed 568 frames each. | The original route failed 15 electrical limits. The repair is placement-specific. The pin bounds use nominal RC and stop at the digital ports. |

## Measured limitations

The earlier Extended wrapper preserves the driven value at clock edges. The [extracted bound](../evidence/route-windows.json) allows at least 0.349 ns from data settling to turn-on under nominal loading. A [timed replay](../evidence/release.json) found brief dips during STOP, reset and disable while the pin was still driving high. The held-release calculation cannot guarantee a glitch-free waveform. External timing remains unmeasured.

The three-clock fast path assumes no extra wire delays. The delay sweep shows adding a clock on both paths loses every four-clock reply. With the two-sample filter, two clocks of delay each way and one clock of input skew, a 12-clock gap alone still failed with a 16-clock bit period. A 24-clock period passed that sampled trial. The image tool checks the first and subsequent setup margins separately.

The [I²C stress experiment](../evidence/noise.json) replays 11,844 conversations using the historical 60 MHz peer. The raw design passes all 465 clean scripts at both 22 and 150 clocks per bit. For isolated spikes it fails 985 of 2,174 trials at 22 clocks and 1,538 of 2,440 at 150. The larger denominator belongs to the 150-clock experiment. The two initial draws use different seeds.

A four-sample **external** filter reduces the 150-clock isolated failures to eight. It breaks all 465 clean 22-clock cases by delaying acknowledgments. The chip's optional reaction filter does not filter the legacy I²C lane inputs. No such external filter is included in the selected chip. Fault-free internal status alone is insufficient to judge the bus.

## Reproducing and reviewing changes

Run `make check` for source provenance, tests and archived reports. Run `make verify` to generate new measurements in the ignored build folder and `make cycle` for the mapped replay. The Linux flow adds actual extracted timing, power connectivity and precheck. Follow [the physical instructions](../physical/README.md). Hardware revision, netlist hashes, process corner, masks, unsupported images and expected failures are kept separate.

Codex implemented the integrated design and harnesses. Independent workers checked loader behavior, application compatibility, noise, formal properties and mapping. Claude Code supplied the pin judge and 12 damaged trace controls, the 13-bit challenge and its expected bytes. An external programmer's protocol and a rebuild in a second environment would further test usability and reproducibility.

## Full gate replay

Run `make map events sensor-map` and then `make gate-matrix`. The matrix
uses the same input bytes for Extended, Events and the filter experiment.
It drives 135 complete program loads per design, including eight independent
vectors, 48 firmware and rule vectors and 512 transactions covering all
128 receive/transmit width pairs. It checks 133,693 clocks per netlist with
Icarus, four-state cell models and behavioral SRAM. Comparison includes
output enables, every driven value, host responses after startup and the
independent pin judge. The archived cell library hashes identify the models.

The [measured matrix](../evidence/gate-matrix.json) keeps experimental options
off. This tests common-mode compatibility. The new options are exercised by
the [separate RTL experiments](../experiments/README.md). Cell and interconnect
delays are absent from these functional replays.

## Sensor alarm bits

Why did seven original cases fail? The fixture loads `sensor/401` and
expects a temperature word of `0x0191`. The [firmware builder](../evals/lab/applications.py)
defaults to all three alarm bits set. The default image is byte-identical
to `sensor/401/7` and returns `0xE191`. Both words encode 25.0625 °C.
Use `sensor/401/0` for the zero-alarm behavior. The frozen test remains
unchanged and its seven failures receive no credit.

The [additional evaluation](../v2/sensor_alarms.py) keeps each master input
waveform fixed. It tries every three-bit alarm setting. Each firmware image
sees seven incorrect addresses, each differing from 0x18 in a different bit.
After each NACK the controller immediately reads register 5 at 0x18. The
test uses one initial reset, then clears and reloads through the real host
port between groups of seven. It reads both groups' status bytes and the
configuration status after every transaction.

The [bus harness](../tests/sensor_bus.sv) feeds the resolved SDA line back
to the DUT. It rejects active highs, ambiguous enables after reset and
drives on other pins. The peer checks every ownership change, including
low drives hidden by the controller. A second check reads the two bytes
and ACK slots at the rising clock edges. Wrong alarm expectations must fail
against the captured trace even when they encode the same temperature.

Run `make sensor-alarms FINAL=/absolute/path/to/runs/wokwi/final` with the
checkpoint 10 netlist and the same Icarus cell models used for the gate
matrix. The [archived results](../evidence/sensor-alarms.json) cover
445,331 clocks on each of the registered RTL and zero-delay gates.
The first edge resets the outputs. The other 445,330 samples match. All
56 explicit cases and 168 status reads passed, with 392 wrong expectations
rejected. This checks programmed flags and address handling. It does not
model analog bus rise times or implement temperature threshold logic.
