# Potato Chip V2

**What if a peripheral has to answer before its firmware gets another turn?**

Give the controller four clocks between its last command bit and its first reply sample. One clock belongs to setup. That leaves three. At 48 MHz, Potato Chip V2 can use those **three clocks (62.5 ns)** to sample a command, update an eight-bit register and begin driving the new value. Meanwhile, ordinary firmware can keep working.

This is a programmable protocol emulator for the Jane Street ASIC competition. The numbers above measure digital first-bit latency at the chip boundary. They exclude external pads, board wiring and the time to transmit the rest of the byte.

## Try a signed position register

Send a seven-bit displacement. The peripheral adds it to its position, wraps at 256 and replies with the new byte. Zero reads the current position. Here is a run from the [frozen protocol exercise](examples/position.json).

| Displacement | +63 | +63 | +63 | +63 | +5 | −2 | 0 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Reply in hex | 3F | 7E | BD | FC | 01 | FF | FF |
| Clocks to first drive | 3 | 3 | 3 | 3 | 3 | 3 | 3 |

```sh
python3 -m v2.demo --move 63 63 63 63 5 -2 0
python3 -m v2.demo --interactive
```

The first command runs your own displacements in the registered RTL. The second lets you change the command and sampling deadline on recorded V1 and V2 traces. See [setup](#reproduce).

The [full position test](evidence/position.json) visits **all 32,768 state/request pairs** with one image and no reset. An incomplete request leaves the old value intact. A complete request commits even if the controller abandons the reply.

We then gave two other execution groups an unrelated job. One decoded a low-speed USB stream and removed stuffed bits. The other timed packet boundaries. In 32 runs with different start offsets, **all 6,144 position replies still began at clock three**. Of those, **5,027 began inside a packet**, from the start of SYNC up to the end-of-packet signal. Replaying 15 packet waveforms at each offset produced exactly the same 4,000 records, including timestamps, as the monitor running alone. A [shorter replay](evidence/position-gls.json) also passed on the routed gate netlist at three corners. [See the pin assignments, controls and limits](docs/demonstration.md). The [ULX3S and Pico bench](fpga/README.md) targets a separate 25 MHz prototype. Board testing remains open.

[How V2 compares with ten public designs](docs/field-comparison.md) includes a stricter test. Swapping just the final request bit must change the very first reply bit. All 512 paired cases and 1,024 readbacks passed in RTL. Two pairs also passed three-corner propagation replay.

## Can it learn an unfamiliar protocol?

A [public draw](blind/RESULTS.md) selected six new tasks after we froze the RTL. One firmware lane handled all six roles in separate runs. A third-party decoder recovered every one of 20 messages from the simulated pins. For the AM230x sensor, the same image waited for an external request, answered 30 µs after release and stayed silent for a short pulse. The [results](blind/results.json) include the 64 negative controls.

A [targeted follow-up](interop/README.md) adds eight more roles. One SD card image answers all 256 CMD8 check patterns. A Microwire device stores and retrieves 64 words, and a four-lane XY2-100 transmitter drives both axes together at 2 MHz. The same suite covers SDQ, digital calipers, four-slot TDM, the TLC5620 DAC interface and RC6 infrared. Run `python3 -m interop.fetch` and `make interop` to replay it.

## What runs in three clocks?

| Component | Job |
|---|---|
| [Reaction engine](v2/rtl/reaction.sv) | Two input sampling stages feed a programmable rule and a registered reply. A 128-bit profile selects pins, polarity, edge, bit order, widths, filtering and drive mode. A rule can mask, XOR, accumulate or read a 16-byte table. |
| [Firmware lanes](v2/rtl/lane_group.sv) | Three groups each schedule one, two or four contexts and share a 256 × 32 SRAM within the group. Lanes can timestamp edges, wait, shift, branch, access memory and exchange messages. |
| [Host and I/O](v2/rtl/tt_lanes.sv) | The host loads a new personality, reads timestamped records and inspects sticky faults. A rule miss goes through a single-entry mailbox to group zero. The other groups keep their slots. |

The useful distinction is **which requests need firmware**. In an [87-byte mixed program](docs/programming.md), a clear high bit selects a local XOR. Setting the high bit selects a firmware lookup that needs 7–10 clocks. The builder rejects a four-clock capture deadline for that mixed image. Only one transaction can occupy the reaction engine at a time.

The [timing checker](docs/timing-certificates.md) reads the emitted bytes, follows both branches of bounded handlers and budgets pin delays. With [illustrative board limits](examples/board.json), the three-clock XOR has 2,484 ps to spare at the first sample. Recheck the image with measured limits before relying on that number.

## What changed from V1?

We used the same final request edge, output-enable observation and one-clock setup requirement on both chips. The [matched RTL comparison](evidence/baseline.json) covers eight byte values and both one-bit strobe values at each deadline.

| Implementation | Worst first drive, XOR / strobe | Complete frames passing a four-clock capture |
|---|---:|---:|
| V1 ordinary firmware | 6 / 6 clocks | 0 of 10 |
| V1 early decision | 4 / 4 clocks | 0 of 10 |
| V2 local rules | 3 / 3 clocks | 10 of 10 |

The extra clock matters because a reply first driven at clock four misses setup for a sample at clock four. On a separate positive-increment control, V2 firmware took 5, 4, 3 and 6 clocks at four scheduling phases. A local rule took 3 at every phase. These are workload-specific latency measurements. The 209 required V1 application passes measure compatibility.

[Programming guide](docs/programming.md) · [Demo and controls](docs/demonstration.md) · [Verification](docs/verification.md) · [Physical flow](physical/README.md) · [Results dashboard](docs/report.html)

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

The [selection report](evidence/iteration.json) ranks 12 combinations of reaction logic and group count. It checks five programs at the external pins for every combination. A design must preserve the single-protocol suite, meet a four-clock first capture with one setup clock and support the independent frame format. Only Extended with three groups qualifies for layout. The report retains every rejection reason. The simultaneous workload above was added after selection.

A [separate experiment](experiments/README.md) addresses two failures that first-bit measurements missed. Advancing the shifter after capture fixes setup on subsequent SPI bits at six clocks per bit. Holding a reply on one request input eliminates a false abort on a legal two-wire handshake. The experiment adds 0.34% mapped logic area and still needs physical validation.

The [48 MHz sensor experiment](experiments/README.md#input-filtering-on-a-real-48-mhz-sensor) combines generic input filtering with a delayed firmware check for START. All 2,880 receiver glitches lasting one to three clocks passed across two draws. Four-clock pulses still disrupt some transactions. This option is separate from the layout candidate.

## Checkpoint 10 physical evidence

The [hosted Tiny Tapeout precheck](https://github.com/danicax/potato_chip_v2/actions/runs/51910966182) passed all [ten checks](docs/checkpoint10-precheck.xml). The [full-netlist propagation replay](evidence/timed-gls.json) exercised normal traffic, three mailbox cancellations and six forced interruptions. A deliberately delayed SRAM caused the first mismatch at clock 423. See [timing scope](docs/demonstration.md#what-the-timed-replay-covers) for the remaining limits.

**Checkpoint 10 · registered G3 at 48 MHz.** The [latest layout](physical/oe_margin/joint.md) keeps the three-clock fast reply (62.5 ns) and all 209 required single-protocol RTL passes. Its [extracted timing](evidence/joint-final.json) has **+305.86 ps setup** and **+63.48 ps hold** at worst across three corners with nominal wiring parasitics.

**What changed since [checkpoint 09](physical/oe_margin/README.md).** The earlier layout failed hold on six paths at 300 ps of clock uncertainty with ±6% delay variation, and 18 paths at 310 ps with ±5%. The new placement passes both tests. Adding 29 delays and a smaller buffer uses 488 µm² of cell area inside the same die. Moving two of those cells preserved setup margin on an SRAM path. The [dashboard](docs/report.html) compares all four trials. The release settings remain 250 ps and ±5%.

**Experimental SRAM routing.** A [clock sweep and three buffer placements](physical/oe_margin/sram.md) probe the limit above 48 MHz. The new placement results are pre-fill estimates. Checkpoint 10 remains the verified layout.

**The two pin regressions passed.** The earlier layout could [drive briefly at START](docs/io-regression.md) or [pull a high reply low during release](physical/release.md). Neither pulse recurred in 1,008 timed cases per test on the new layout. The broader output-path test passed 18,144 simulations. The full gate netlist also passed 568 protocol frames and a separate firmware replay. The image builder still rejects conflicting preloads and unsupported timing.

**Sensor alarms.** The [live bus test](docs/verification.md#sensor-alarm-bits) checks all eight alarm states against seven incorrect addresses on both RTL and gates. The original seven failures remain in the score. Their default firmware sets the three alarm bits and their expected replies clear them. Explicitly programming the required state passes all seven.

**Reproducibility and limits.** A [repeat from the independently rebuilt parent](evidence/joint-repeat.json) matched the gate netlists, mask geometry, extracted timing and pin traces on the same VM and PDK. At 300 ps uncertainty the new layout still fails setup with ±6.15% delay variation. Other toolchains, external mux and pad delays, board timing and fabricated silicon remain unverified.

The [older Extended route](physical/eco/README.md) and its [clean rebuild](physical/rebuild.md) remain negative controls. Use `make oe-bundle` to prepare the registered project, then follow the [physical flow](physical/README.md) for the placement-specific edits. The older `make bundle` target generates the original Extended design.

## Why the earlier layout was replaced

The first Extended route met the clock but failed ten slew, four capacitance and one fanout limit. The repair added seven buffers and 36 delay cells. The worst data-before-enable bound improved from −2.255 ns to +0.349 ns at the digital boundary. The one-clock release assumption fails in some forced-release simulations. [The paired reports](evidence/route.json) tie each measurement to the exact RTL, netlist, GDS and checks. The repair script requires the recorded placement. A fresh route must be checked independently.

## Reproduce

Install Python 3.9+, a C++ compiler, make, Verilator, Icarus Verilog and Yosys with ABC. Place an OSS CAD Suite installation or symlink at `.tools/oss-cad-suite` for the pinned S13 harness. The new tests also use these tools on PATH. No checkout of V1, remote service or Python package installation is needed for the basic tests.

```sh
make demo        # captured XOR waveforms and live signed position replies
make compare     # regenerate the V1/V2 comparison
make position    # all accumulator transitions and the simultaneous capture
make monitor     # passive low-speed USB, errors, skew and clock drift
make timed       # checkpoint 10, three SDF corners, includes the combined demo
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
