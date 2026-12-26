# Potato Chip V2

A programmable protocol emulator for the Jane Street ASIC competition. A small event engine handles the response that must reach the wire immediately. A programmable processor handles the rest. Both are loaded through the production host port.

**Checkpoint 10 · registered G3 at 48 MHz.** The [latest layout](physical/oe_margin/joint.md) keeps the three-clock fast reply (62.5 ns) and all 209 required single-protocol RTL passes. Its [extracted timing](evidence/joint-final.json) has **+305.86 ps setup** and **+63.48 ps hold** at worst across three corners with nominal wiring parasitics.

**What changed since [checkpoint 09](physical/oe_margin/README.md).** The earlier layout failed hold on six paths at 300 ps of clock uncertainty with ±6% delay variation, and 18 paths at 310 ps with ±5%. The new placement passes both tests. Adding 29 delays and a smaller buffer uses 488 µm² of cell area inside the same die. Moving two of those cells preserved setup margin on an SRAM path. The [dashboard](docs/report.html) compares all four trials. The release settings remain 250 ps and ±5%.

**Experimental SRAM routing.** A [clock sweep and three buffer placements](physical/oe_margin/sram.md) probe the limit above 48 MHz. The new placement results are pre-fill estimates. Checkpoint 10 remains the verified layout.

**The two pin regressions passed.** The earlier layout could [drive briefly at START](docs/io-regression.md) or [pull a high reply low during release](physical/release.md). Neither pulse recurred in 1,008 timed cases per test on the new layout. The broader output-path test passed 18,144 simulations. The full gate netlist also passed 568 protocol frames and a separate firmware replay. The image builder still rejects conflicting preloads and unsupported timing.

**Sensor alarms.** The [live bus test](docs/verification.md#sensor-alarm-bits) checks all eight alarm states against seven incorrect addresses on both RTL and gates. The original seven failures remain in the score. Their default firmware sets the three alarm bits and their expected replies clear them. Explicitly programming the required state passes all seven.

**Reproducibility and limits.** A [repeat from the independently rebuilt parent](evidence/joint-repeat.json) matched the gate netlists, mask geometry, extracted timing and pin traces on the same VM and PDK. At 300 ps uncertainty the new layout still fails setup with ±6.15% delay variation. Other toolchains, external mux and pad delays, board timing and fabricated silicon remain unverified.

The [older Extended route](physical/eco/README.md) and its [clean rebuild](physical/rebuild.md) remain negative controls. Use `make oe-bundle` to prepare the registered project, then follow the [physical flow](physical/README.md) for the placement-specific edits. The older `make bundle` target generates the original Extended design.

[Architecture and programming guide](docs/programming.md) · [Verification](docs/verification.md) · [Physical flow](physical/README.md) · [Downloadable results dashboard](docs/report.html)

## Boundary checks and loader experiment

[Boundary results and replay instructions](docs/boundary.md) cover SPI sample skew, reactive I²C and SWD, stuck clocks, pull-up delay, sampler structure and injected loader errors. Use `make boundary` for the full replay, `make release-check` for the checkpoint 10 layout bundle and `make loader-area` for the CRC experiment. The timeout firmware runs on checkpoint 10. The separate CRC loader has simulation, formal and mapping evidence only.

## New firmware options

On either V2 design, [fixed-clock SPI and two-wire request/acknowledge](docs/firmware-profiles.md) now run as ordinary lane programs. SPI6 supports a synchronous 8 MHz controller with no clock pauses. The ACK programs need only one request pin and one open-drain reply pin. Choose four-clock ACK latency or nine clocks with four-sample filtering. Run `make profile-images` to build all six images.

## First-bit latency and mapped area

| Design | Echo | XOR | Running sum | Register | Table | Mixed lookup | Logic µm² |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fused | 6 | 6 | 6 | 10 | 10 | — | 332,193 |
| Lean | 3 | 3 | 3 | 3 | 10 | 10 | 331,532 |
| Mirror | 3 | 3 | 3 | 3 | 3 | 10 | 344,044 |
| Extended | 3 | 3 | 3 | 3 | 3 | 10 | 347,638 |

Worst observed clocks from the final external command sample to the first driven reply, with four scheduled lanes in the responding group. These are digital pin tests. Ordinary bits are eight clocks apart. A four-clock first capture leaves one setup clock on the three-clock path. The mixed program uses a real SRAM read on a subset of commands.

The routed candidate uses **Extended with three groups and registered I/O**. Extended is the only variant here with arbitrary input pin assignments, 1–16 command bits, 1–8 response bits, selectable edges, bit order, open drain and filtering. A separate 13-bit protocol written after the hardware freeze exercised those features. One, two and three groups currently preserve 124, 159 and 209 of the 209 required application passes. Concurrent protocols are optional.

## Repeat the architecture comparison

The [selection report](evidence/iteration.json) ranks 12 combinations of reaction logic and group count. It checks five programs at the external pins for every combination. A design must preserve the single-protocol suite, meet a four-clock first capture with one setup clock and support the independent frame format. Only Extended with three groups qualifies for layout. The report retains every rejection reason. Simultaneous protocols carry no score.

A [separate experiment](experiments/README.md) addresses two failures that first-bit measurements missed. Advancing the shifter after capture fixes setup on subsequent SPI bits at six clocks per bit. Holding a reply on one request input eliminates a false abort on a legal two-wire handshake. The experiment adds 0.34% mapped logic area and still needs physical validation.

The [48 MHz sensor experiment](experiments/README.md#input-filtering-on-a-real-48-mhz-sensor) combines generic input filtering with a delayed firmware check for START. All 2,880 receiver glitches lasting one to three clocks passed across two draws. Four-clock pulses still disrupt some transactions. This option is separate from the layout candidate.

## Why the earlier layout was replaced

The first Extended route met the clock but failed ten slew, four capacitance and one fanout limit. The repair added seven buffers and 36 delay cells. The worst data-before-enable bound improved from −2.255 ns to +0.349 ns at the digital boundary. The one-clock release assumption fails in some forced-release simulations. [The paired reports](evidence/route.json) tie each measurement to the exact RTL, netlist, GDS and checks. The repair script requires the recorded placement. A fresh route must be checked independently.

## Reproduce

Install Python 3.9+, a C++ compiler, make, Verilator, Icarus Verilog and Yosys with ABC. Place an OSS CAD Suite installation or symlink at `.tools/oss-cad-suite` for the pinned S13 harness. The new tests also use these tools on PATH. No checkout of V1, remote service or Python package installation is needed for the basic tests.

```sh
make check       # unit and integration tests plus archived evidence audit
make images      # three binary programs with timing and resource reports
make integrated  # prove six clocked invariants on both complete RTL designs
make registered-proof  # prove four properties of the proposed port bank
make io-regression  # rerun pin timing, interrupted loads and in-flight recovery on both designs
make io-proof    # prove seven clocked properties on registered data and enables
make io-apps     # regenerate 327 application traces and replay them on the new candidate
make verify      # rebuild RTL evidence, stress results and bounded proofs in build/
make shortlist   # rerun 1,920 frames using the checked archived qualification
make protocols   # full SPI modes, interrupted transfers and closed-loop handshakes
make events      # separate event experiment, equivalence check and cell mapping
make sensor-stress # test clean traffic, receiver noise and a firmware timing guard
make dashboard   # render docs/report.html from checked evidence
make gate-matrix # after make map events sensor-map, replay 568 frames on each netlist
```

Open [the local dashboard](docs/report.html) in a browser. Its two tabs work without a server. GitHub displays the HTML source in the repository viewer.

For the full mapped cycle, supply the IHP cell models and library described in [physical](physical/README.md) and run `make cycle`. The gate replay also needs `.tools/sg13cmos5l_stdcell.v` and `.tools/sg13cmos5l_udp.v`. Rebuilding the physical trial requires the prepared IHP Linux environment. For the registered layout, run `make oe-bundle` into a fresh output directory and follow the [route and replay procedure](physical/oe_eco/README.md#reproduce-the-checks).

## Repository boundary

V2 RTL, tools and experiments live under [v2](v2). [reference.lock.json](reference.lock.json) pins the imported V1 implementation, workload generators and earlier isolated experiments to their origin and byte hashes. Their historical results describe that earlier work. V2 results live in [evidence](evidence). Imported modules are retained for direct dependencies and context. Commands in the historical documentation may rely on the larger original repository.

The user-facing timing target is 48 MHz. The sensor suite uses 48 MHz. The separate historical noise sweep uses a 60 MHz traffic generator. No passing precheck, post-route timing or submission readiness is implied by a successful software regression.
