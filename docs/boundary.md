# Where the chip meets the board

The [boundary record](../evidence/boundary.json) separates the routed checkpoint 10 logic, new firmware for that logic, and an experimental CRC loader. All runs use one protocol at a time. The RC and SPI budgets are estimates. Board and silicon qualification remain open.

## What to run

| Command | Checks |
|---|---|
| `make check` | Existing unit and evidence checks, deliberate input synchronizer bypasses, wrong GDS and damaged coverage records |
| `make boundary` | Generate the registered RTL, run closed-loop peers, measure SPI, inspect sampler fanout, exercise the guard, prove its safety conditions and compare with the frozen JSON |
| `make loader-area` | Map both RTLs with the same IHP library. Set `V2_LIB` if the local library differs from the default path. |
| `make release-check` | Validate the final physical report, verify the compressed checkpoint 10 files against their original hashes and regenerate the source package under `build/checkpoint10` |

Use the [V2 dependencies](../README.md#reproduce). An ordinary host and the open-source CAD suite suffice for the boundary suite. Area mapping needs the IHP Liberty file. The layout job uses the local post-fill artifacts in [release/checkpoint10](../release/checkpoint10) to avoid routing under a CI time limit. The [GDS workflow](../.github/workflows/gds.yml) uses the Tiny Tapeout custom GDS action and its separate precheck. Only a successful hosted run establishes a hosted precheck pass.

## Which SPI rate to try first

Start at 4.8 MHz with the rules profile. At 48 MHz, that gives ten chip clocks per bit. The [peer](../v2/boundary_spi.py) delays any subset of MOSI, SCLK and CS by one sampled tick. It keeps the original external capture times. Each mask covers four modes and all 256 commands with independent image loads.

| Profile | All masks, wrong or missing reply | Any timing or data failure |
|---|---:|---:|
| 8 MHz fixed firmware | 3,068 / 8,192 | 6,144 / 8,192 |
| 6 MHz rules | 0 / 8,192 | 4,064 / 8,192 |
| 4.8 MHz rules | 0 / 8,192 | 0 / 8,192 |

The six-clock firmware assumes a synchronous controller with a specific phase relationship. All three profiles passed their unshifted controls. With SCLK alone delayed, 6 MHz returned all bytes correctly but missed the one-clock setup guard 1,016 times. These artificial shifts measure sensitivity. They give no probability of metastability.

A separate calculation uses the latest observed clock-to-port arrival for UIO 3 over all nine routed SDF selections. The shortest interval between a data launch and the peer sample is two clocks at 6 MHz or three at 4.8 MHz. Allow one clock for the unknown sampling phase, 2.984 ns for data propagation, and the [competition FAQ’s estimated 10 ns pad and mux round trip](https://blog.janestreet.com/protocol-emulator-asic-competition/). That leaves 7.85 ns and 28.68 ns respectively, before extra board delay, jitter, aperture and peer setup. First enable has its own 4.849 ns delay and a longer interval. This estimate assumes an exact integer clock ratio with aligned input signals. No physical turnaround guarantee follows.

## Bounded I²C on the existing layout

The [firmware](../v2/bounded_i2c.py) builds to `build/boundary/i2c-bounded.bin`. Use the normal checkpoint 10 loader on the 553-byte image. Connect SCL on UIO 0 and SDA on UIO 1 with external pull-ups. On an initially idle, single-controller bus it reads register 0x1B at address 0x52. The host record holds 0–255 for the byte, 256 for NACK, or 257 for timeout. Timeout releases both outputs and stops the lane. The host should repair a stuck target, check for an idle bus, clear, and reload before retrying. Releasing pins does not force a stuck peer high.

Both images passed 45 interactive controller cases, including a held clock at every one of 38 pulse positions. The original firmware still waited after 100,000 clocks at pulses 2, 9 and 37. The new program reported timeout after 1,441–1,442 clocks from the start of the hold, including the controller’s own low phase. After external release each retry read 0xA6 without a chip reset. The same harness ran seven SWD identification reads including two parity errors. It does not implement general SWD debugging or multi-controller arbitration.

The [busy-bus regressions](../tests/test_boundary.py) also hold SCL, SDA or both low through reset and loading. Both loader designs stayed high impedance and reported 257 at clock 1,160. A target that held SDA after the final NACK prevented STOP. The controller timed out 1,156 clocks after releasing SDA, with both drivers off.

For the pull-up check, released wires rise towards VDD with a single RC time constant. The receiver switches high at 70% of VDD. We separately check the 30–70% interval against the Standard-mode 1,000 ns limit in [NXP UM10204, table 11 and §7.1](https://www.nxp.com/docs/en/user-guide/UM10204.pdf). The 2.2 kΩ / 50 pF and 4.7 kΩ / 100 pF cases pass this criterion. A 10 kΩ / 400 pF bus still supplied the right byte in simulation but missed the rise limit at 3,389 ns. Firmware waits for the observed SDA rise at STOP before reporting success. These stimulus points are illustrative and do not validate a particular board.

## Guarded START on a separate design

On checkpoint 10, a changed payload bit turned a B7 reply into B6 while status stayed 03. The [new RTL](../experiments/loader_guard.svh) requires a CRC-16/CCITT-FALSE prefix for every load. Use `experiments.loader_guard.load(image)` instead of the original host helper. For a strobe host, convert the result with `chip.host.slow`. Both preserve the original image.

1. Send CLEAR and BEGIN. Send four command bytes 0x40–0x4F carrying the expected CRC, most significant nibble first. The polynomial is 0x1021 with initial state 0xFFFF, no reflection and no final XOR.
2. Transfer the image as data and issue START. A rejected START keeps RUN low and sets status bit 7 at 0x77, or 0xF7 on the strobe port. Clear or begin a new image to reset the error. A desynchronized slow host still needs the reset wire.
3. Check status and issue a known-answer transaction. The checksum covers the incoming bytes. It provides neither authentication nor readback of stored SRAM.

As a positive control, the guard accepted all three intact images and each produced its expected reply. The test flipped all 5,536 individual payload bits across three programs and 16 checksum bits. It also exercised 52 truncated images, 114 reset or deselection interruptions and four malformed sequences. Ten assertions passed induction with reset on the first edge and arbitrary SRAM read data. Four concern the guard. The proof checks authorization and silence on rejection. It does not prove compiler semantics, the CRC algorithm for arbitrary streams or absence of CRC collisions. [Matched mapping](../evidence/loader-area.json) added 38 flops and 1.51% logic area. Placement, routing, physical checks and gate timing have only been completed for the original checkpoint.

## Remaining evidence

The [structural audit](../v2/cdc_audit.py) checks two sampling stages on each protocol pin and the slow strobe and checks that stage one feeds only stage two. UIO 7 also serves as the fast synchronous data selector. Bundled host data, tile enable and reset depend on the [host timing contract](../chip/MANUAL.md#the-host). Physical synchronizer placement, metastability rate, full-chip delay-annotated simulation, real power cycling, calibrated pad models and board measurements remain open. Debug halt with state retention, single-step and general SRAM readback are also open.
