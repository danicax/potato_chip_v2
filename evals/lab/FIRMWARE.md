# What the new firmware can do on S13

The same 48 MHz design now runs all 320 original application cases. It passed **313**, including every case that passed before. All seven failures concern a disagreement about the initial state of the sensor. The separate test that specifies those bits passed seven out of seven.

Each column is a collection of images for the same chip. The harness chooses an image by public profile before presenting any traffic. A single image handles every transfer, concurrent protocol, fault and retry **within** its case. A different case may load a different image. The programmable logic, memory macros and layout are unchanged.

## Verilog replay

| Workload | [Original](baseline.json) | [Sensor and faults](evidence/peripherals.json) | [Combined](evidence/combined.json) | Smallest passing margin in combined run, clocks |
|---|---:|---:|---:|---:|
| Temperature sensor | pending | 20/27 | 20/27 | 28 |
| Fault injection | pending | 71/71 | 71/71 | 0 |
| I²C recovery | 12/12 | 12/12 | 12/12 | 35 |
| Two active protocols | 80/80 | 80/80 | 80/80 | 5 |
| All seven pins | pending | pending | 12/12 | 4 |
| UART to SPI and back | pending | pending | 12/12 | 1 |
| UART discovery | 50/50 | 50/50 | 50/50 | 749 |
| UART clock tracking | 18/56 | 18/56 | 56/56 | 41 |
| **Total passed** | **160** | **251** | **313** | |
| Failed | 38 | 45 | 7 | |
| Pending | 122 | 24 | 0 | |

The three reports use the same ordered input, output, profile and deadline fingerprint. The combined run covers 8,880,990 application clocks. The judges also rejected 6,068 intentionally damaged traces. These controls earn no chip passes. Margin measures time until the last permitted protocol event. A zero is expected for an exactly timed pulse. Static setup and hold slack are separate physical measurements.

### Why seven sensor tests are still red

Two identity-and-temperature tests request profile `sensor/401` and expect register 5 to hold `0xe191`. Seven foreign-address tests request that same profile and expect `0x0191` after an unanswered probe. Both values encode 25.0625 °C. They differ in all three alarm bits. The firmware keeps those bits stable when another address is probed. It sets them to 7 for the original profile.

[The separate replay](evidence/flags.json) sets the alarm bits explicitly to zero through `sensor/401/0` for the seven foreign-address cases. Inputs, expected pin transitions, report requirements and judge are identical. Neither the original workload nor the original results are edited. The test suite verifies this separation.

## Capabilities and limits

* [Sensor](../../arch/firmware/sensor.py) emulates the MCP9808 manufacturer, device and temperature registers with one or two addresses from 0x18 through 0x1f. It supports repeated START, a separate pointer and stream per address, and a host-armed NACK at the write address, pointer or read address. It advances at the accepted temperature read address, including a short read, then holds the last sample. Set alarm bits in the supplied samples. The image does not model thermal physics, configuration registers, arbitrary bus aborts or a stuck-bus watchdog.
* [Fault programs](../../arch/firmware/inject.py) pull SDA or SCL low relative to an observed trigger, hold SDA through a selected recovery clock, or act as one 1-Wire Read ROM device with a corrupt first reply and a correct CRC on retry. The frozen cases cover one to three clocks of pulse width and eight bit positions across the ROM. A one-clock digital pulse is about 20.8 ns. The experiment does not model analog filtering or rise time.
* [Seven-pin operation](../../arch/firmware/parallel_io.py) pairs SPI target and UART receive lanes in one group. Two other groups run the I²C target with timeout recovery. The frozen tests check overlapping traffic and host reports. This image uses the existing I²C target, separate from the temperature sensor.
* The [bridge](../../arch/firmware/parallel_io.py) runs 8N1 at 1.2 Mbaud and mode-0 SPI at 2.4 MHz. A received start schedules chip select at +424 clocks and starts the reply at +624 clocks. The shortest tested command interval is 440 clocks, including an extra idle bit. It has fixed service slots with no arbitrary backpressure.
* The [tracking receiver](../../arch/firmware/tracking.py) uses one full-speed lane. It begins at 40 clocks per bit, estimates phase from transitions, and changes the period estimate by at most one clock per transition. All 56 six-frame ramps passed. In the independent [cold-start test](evidence/cold.json) each run begins with an empty receiver and sends all 256 byte values in shuffled order with no gaps. Periods 38 through 42 passed. Periods 36 and 37 lost records. Periods 43 and 44 missed reporting windows. These are measured points for the chosen order and phase.

## Checks beyond the score

The optional unmodified Adafruit MCP9808 driver ran against a bit-level controller and the firmware model. The identical 711,744 pad clocks and host commands were replayed on Verilog. It read 12 signed values at 100 and 400 kHz, rejected two incorrect chip identities, distinguished two live addresses, and recovered from all three one-shot NACK stages with an explicit application retry. The driver used the same three pinned wheels as the [reference run](README.md#run-the-unmodified-driver).

The [full-memory run](evidence/capacity.json) loaded 250 distinct 16-bit samples split 119 and 131 between two addresses. Six words hold pointers and stream bounds. The controller interleaved 254 temperature reads and 18 identity reads, with 11 host-triggered NACKs and retries over 1,660,248 clocks. Both targets held their final values after exhaustion. The verifier saw 25 timer wraps. The firmware generator rejected the extra sample before loading.

The [interactive SPI peer](evidence/bridge-peer.json) changes MISO after observing chip select or a falling clock edge. Each reply after the first is the preceding command XOR 0xa5. Two 513-command streams at the shortest interval passed with eight clocks of delay, covering both initial phases of the two-lane group and all byte values. In a separate 17-command sweep, delays 0 through 11 clocks passed and delays 12 through 15 produced wrong replies. SPI rising edges occur 10 clocks after chip select and each falling edge. Success past that edge reflects where this receiver samples. It is unsafe to treat this as an electrical setup-time guarantee.

The [routed gate replay](evidence/gates.json) matched all 320 original cases and the seven explicit-flag rechecks, including the seven failing verdicts on the original suite. It checked output enables and driven values over 9,159,641 clocks including boot and drain, plus 2,234,284 host reads. It detected a wrong host byte, an incorrect enable, an inverted driven bit and a partial record. This is two-state functional equivalence for the exercised traces with no annotated delays. It provides no analog, timing or silicon signoff.

## Reproduce

Use the project's usual tools and run from the repository root.

```sh
python3 -B -m unittest evals.tests.test_application_firmware evals.tests.test_firmware_scores
python3 -B -m unittest discover -s desk/tests
python3 -B -m evals.lab.run --backend evals.lab.applications --rtl --jobs 4 --output build/peripherals.json
python3 -B -m evals.lab.compare evals/lab/evidence/peripherals.json build/peripherals.json
make lab-firmware
python3 -B -m evals.lab.cold --rtl
python3 -B -m evals.lab.capacity --rtl
python3 -B -m evals.lab.bridge_peer --rtl
make lab-device
make lab-gates
```

`make lab-firmware` replays the original suite, compares with both the original and combined archives, then runs the seven explicit-alarm cases separately. A lost pass fails the comparison. To require a perfect score, append `--strict` to the combined lab runner in the Makefile. This currently exits unsuccessfully on the seven original cases.

`make lab-device` requires the [optional offline wheels](README.md#run-the-unmodified-driver). `make lab-gates` requires the pinned Liberty file, Yosys, Verilator and a C++ compiler. It checks input hashes against the [established gate reference](../../review/evidence/S10D/full48.json), recompiles the exported S13 netlist and writes `build/firmware-gates/report.json`. The simulation uses a behavioral SRAM model. The full-memory and routed runs are separate from routine unit tests.
