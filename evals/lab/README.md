# Application workloads at 48 MHz

These are experiments for the chip's programmable I/O. Each case starts with a fresh program image. A retry, second address or overlapping device within one case **never** reloads the image. All schedules use the 48 MHz chip clock. No physical board is involved.

See [the firmware comparison and limits](FIRMWARE.md) for all three Verilog runs, the live driver, the routed gate replay and the seven conflicting sensor cases. The baseline below remains available for comparisons.

## Run

From the project root, with the usual OSS CAD tools linked under `.tools`, run

```sh
python3 -B -m unittest evals.tests.test_lab evals.tests.test_lab_reports
python3 -B -m evals.lab.run --jobs 4
make lab
make lab-check
python3 -B -m evals.lab.run --rtl --case stop-race-120-0
```

The first command checks the judges, the independent sensor model, the comparison logic and a small Verilog sample. The second runs all supported workloads on the lane model. `make lab` performs the full model and Verilog replay. `make lab-check` runs that replay and compares it with [the saved S13 baseline](baseline.json). Run one of the last two full targets as needed. The normal repository test discovery includes the fast checks. A single case writes a separate report under `build/lab`.

The desk shows the latest full results in **Evals & tests** and **Scores**. Without a local run it reads the archived baseline. During a new run an incomplete marker takes precedence. A failed judge calibration or simulation aborts the run and leaves it incomplete. A design can miss its targets and still produce a valid measurement. Use `--strict` to require every case to be implemented and pass.

## Workloads

| Priority | Family | Cases | Contract |
|---|---|---:|---|
| P0 | Sensor | 27 | MCP9808 read subset. Probe, read two identity registers, repeated START, status bits, signed temperatures from −40 to 125 °C, every single-bit foreign address, changing values and seven paired addresses. |
| P0 | Inject | 71 | NACK at three transaction stages and retry, 42 exact one-to-three-clock pull-downs around a sample, 18 stuck-SDA releases on selected recovery clocks, eight corrupt 1-Wire ROM reads followed by clean retries. |
| P0 | Recovery | 12 | Hold I²C low or high at address or data ACK, require the target to release on watchdog expiry and receive another write at 100 or 400 kHz. |
| P1 | Concurrent | 80 | 36 I²C timeouts with unrelated UART traffic, 10 STOP races within two clocks of expiry and 34 SPI plus UART transactions with competing host reports. |
| P1 | Seven pins | 12 | I²C, SPI and UART at once. Match each pin and the shared stream of reports across an I²C fault and recovery. |
| P1 | Bridge | 12 | Sixteen bytes per case in both directions through scheduled UART and mode-0 SPI slots. Sweep four independent data seeds and three inter-byte spacings. |
| P2 | Discovery | 50 | Five baud rates, five formats, and one or two bytes. Return every interpretation still consistent with the prefix, including incomplete slow frames. Different senders can intentionally produce indistinguishable prefixes. |
| P2 | Tracking | 56 | Six frames, nominally 40 clocks per bit. Ramp the bit period in either direction, with and without alternating one-clock jitter. Final changes cover 0, 2.5%, 5% to 7.5% in 0.25 percentage point steps and 10%. |

These are 320 **scenarios**. They include deliberately ambiguous inputs. The drift ramp changes the nominal period between frames. Only the jitter varies inside each frame. A passing point demonstrates the tested data and phase only. The bridge specifies fixed service slots and a timed MISO stimulus. It does not model arbitrary backpressure. Exact, single-clock fault placement is an application requirement. The injection pulses are digital and make no claim about analog rise times, ringing or electrical tolerance.

## S13 baseline

The frozen application set covers 320 scenarios and 6,068 damaged control traces. S13 ran 198 scenarios covering 2,841,154 input clocks per replay. It passed 160. The remaining 122 scenarios await firmware and contribute no passes. Replaying one waveform under two different legal UART format labels is intentional.

| Verilog replay | Passes | Observation |
|---|---:|---|
| I²C recovery | 12/12 | The target releases the bus and accepts the retry. |
| Two active protocols | 80/80 | All expected records arrive, including on watchdog collisions. |
| UART discovery | 50/50 | 45 distinct input traces. All masks match the codebook, including ties. |
| UART tracking | 18/56 | 23 wrong-value failures and 15 missing-record failures. |

The fixed UART receiver passes the four tested ramp and jitter combinations through a 5% change in bit period. The first failing point is a 5.25% reduction with alternating one-clock jitter. The final byte should be 0x33. The receiver reports 0xb3 at clock 2848. Reproduce with `python3 -B -m evals.lab.run --rtl --case ramp--1-2.1-1`. This is a limit of the supplied firmware on these vectors. It does not establish a universal UART tolerance or an RTL defect.

## How the judges work

- `contract.py` checks all output-enable and pin changes, including extra pulses hidden by a second open-drain driver. Each allowed interval includes both endpoint clocks. Host reports must be causal and complete. Independent groups can report in either order within their windows. A missed timed action, lost event or machine fault fails the case even if every visible byte looks right.
- `controls.py` exercises both boundaries and rejects damaged traces before any score counts. Synthetic traces calibrate the judge. They never earn a chip pass. Additional tests reconstruct bytes, check an independent CRC recurrence, and detect changed identities, cross-address replies, stale readings, missing releases and duplicate reports.
- `s13.py` combines existing firmware images without editing them. The I²C target at address 0x52 handles the watchdog tests. It cannot impersonate an MCP9808. The UART receive example has a fixed bit period. The judge scores discovery firmware with the existing independent codebook oracle.
- The lane model resolves pads from actual output enables on each clock. Icarus replays those pads on the Verilog. The comparison checks every output level and enable, every status mark and every host read through the final drain. Host deadlines use instruction timestamps. The margin in the report is the smallest remaining time to an upper deadline among passing cases. It is a protocol margin in clocks, separate from electrical setup and hold.
- A profile with no implementation is marked **not run**. The reference sensor, negative controls and unimplemented workloads are excluded from S13's pass count.

## Run the unmodified driver

The optional integration runs [Adafruit's MCP9808 driver](https://github.com/adafruit/Adafruit_CircuitPython_MCP9808) and its bus and register helpers from three hash-pinned wheels. Download once, then run offline.

```sh
python3 -m pip download --only-binary=:all: --no-deps --require-hashes -r evals/lab/requirements.txt -d build/lab-wheels
make lab-driver
```

No global installation is required. Run this target in a fresh process. CPython supplies type annotations and the MicroPython constant helper. A separate Python master samples the data line and aborts on a missing ACK. The reference target decodes address and pointer bits directly from wire transitions. The driver checks manufacturer and device identity before it converts the signed result. The application explicitly retries once after a NACK. The harness checks bus unlock and successful retry without resetting the sensor. The two corrupt-identity controls must be rejected by the driver.

The reference device implements only these reads and synthetic status bits. Its transactions are cross-checked against the independent slot generator. Running this command provides evidence for the **test apparatus**. Passing the same wire contract on a chip will require new firmware.

## Compare implementations

Write a Python backend exposing `program(profile)` and `capture(stimulus, code, rtl=False)`. The first returns a program or `None` for an unsupported profile. The profile encodes static device settings or fault requests. The second receives only the clock rate, duration, pin list and peer transitions. It returns a `contract.Trace` with every drive change from an initially released state, timed host records and all three diagnostic flags. Backends are responsible for replaying Verilog when RTL evidence is requested.

```sh
python3 -B -m evals.lab.run --backend my_backend --rtl --output build/candidate.json
python3 -B -m evals.lab.compare evals/lab/baseline.json build/candidate.json
```

The comparison requires the same evidence level, frequency and SHA-256 over the ordered workloads including input edges, expected outputs and deadlines. It checks controls and recomputes the summary, then lists every new pass, regression and newly exercised failure. A missing case, a previously exercised case becoming unsupported or any lost pass fails the comparison. A gain elsewhere cannot cancel a regression.
