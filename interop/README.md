# Eight more protocols on frozen V2

Two devices respond to an external controller, three receivers report what they heard, and three transmitters generate waveforms. All eight passed in the registered checkpoint 10 RTL, using ordinary lane firmware. We chose these roles to exercise behaviors the [first six protocols](../blind/RESULTS.md) rarely needed. This is a targeted follow-up, separate from the public draw.

[Machine-readable results](results.json) · [Firmware](firmware) · [Additional unit tests](../tests/test_interop.py)

| Role | What passed | Chip clock | Wire rate | Image bytes |
|---|---|---:|---:|---:|
| [SD card](firmware/sdcard_sd.asm) | 516 native CMD8 → R7 exchanges | 48 MHz | 400 kHz, 200 kHz and variable | 908 |
| [Microwire memory](firmware/microwire.asm) | 131 commands, all 64 addresses | 48 MHz | 750 kHz | 800 |
| [Digital caliper](firmware/caliper.asm) | 28 signed metric and inch readings | 250 kHz | 8.93–12.5 kHz | 137 |
| [SDQ](firmware/sdq.asm) | Every byte value after a break | 10 MHz | 100 kbit/s | 93 |
| [TDM](firmware/tdm_audio.asm) | 64 frames, four 16-bit words each | 48 MHz | 3 MHz bit clock | 612 |
| [TLC5620 DAC controller](firmware/tlc5620.asm) | 320 writes in 64 batches | 48 MHz | 1 MHz within a word | 616 |
| [RC6 infrared](firmware/ir_rc6.asm) | 256 mode-0 address and command pairs | 1 MHz | 444 µs half-bit | 680 |
| [XY2-100 scanner interface](firmware/xy-axis.asm) | 256 pairs of simultaneous 16-bit positions | 48 MHz | 2 MHz bit clock | 1,465 |

The 1,827 total counts the units in the table. They differ in length and complexity. The [30 additional controls](results.json) include damaged traces, invalid requests, interrupted transfers and boundary cases. Image sizes include initialized data RAM. Transmitters reload between bursts. All eight use the same unmodified chip. The reaction engine is idle.

## Two devices with a controller on the other end

**SD card.** The [peer](targets.py) sends `48 00 00 01 AA 87`, then lets go of CMD. V2 checks the header, voltage field, CRC7 and end bit, leaves three clocks free, and returns `08 00 00 01 AA 13`. One image covers all 256 check bytes at 400 kHz plus four at 200 kHz. The firmware starts with the CRC remainder of the fixed four-byte prefix and folds in the incoming byte. Flipping the direction bit changes the outgoing CRC/end byte by a constant XOR of 0x94. The independent judge recomputes [CRC7](https://www.sdcard.org/cms/wp-content/themes/sdcard-org/dl.php?f=Part1_Physical_Layer_Simplified_Specification_Ver7.10.pdf#page=104) over each complete prefix.

The first firmware passed the fixed-rate cases and failed on the 68th request of a second sweep. We shuffled all 256 patterns with seed 20261226, varied each clock period between 120 and 200 chip ticks and allowed either phase to shrink to 45 ticks. With pattern 0x1B the last high phase lasted 45 ticks and the next low phase lasted 58. The firmware was still calculating CRC when it should have been counting turnaround clocks. In the [minimized regression](../tests/test_interop.py), the prior image asserted CMD at tick 6,425 instead of 6,305. Folding CRC into reception fixed it. The same image now passes all 516 exchanges. This sweep stresses digital timing and makes no claim about the electrical compliance of the generated clock.

The tests check direction on every clock, the nine samples around each response bit, and the reported check byte. The target ignores bad CRCs, an incorrect end bit, a different voltage code, command or sender. A stopped clock during reception or transmission triggers the firmware timeout. A fresh request then works without a reset. This covers native CMD8, voltage code 1 and R7 only. It omits initialization sequencing, DAT lines and block transfers.

**Microwire.** One boot accepts write enable, 64 writes, write disable, a protected write attempt and 64 reads in reverse order. The [93xx-style interface](https://ww1.microchip.com/downloads/en/devicedoc/21749f.pdf#page=9) supplies the dummy zero and shifts the actual 16-bit SRAM word. A second 600 kHz peer interrupts a write after 15 bits and a read after seven. The following read must still work. The test checks both the wire decoder and the chip's host records. This is volatile memory with a single-word read/write subset. It omits erase, write-busy time, sequential reads and nonvolatile storage.

## Watching an input

The [receivers](receivers.py) leave every output disabled. The judge compares V2's host records with the unmodified upstream decoder and independently checks the record timestamps, including 16-bit timer wrap.

* The caliper sends a 16-bit magnitude and eight flags, least significant bit first. The lane reports magnitude and flags for interpretation by the host. A short frame times out after 10 ms. The following reading succeeds.
* SDQ measures each low pulse. Boundary tests separate 50 from 51 clocks, and 120 from 121. A break discards a partial byte. This is a receive-only digital link.
* TDM uses a one-clock sync followed by four 16-bit slots and a gated clock between frames. A new sync cancels an incomplete frame. The lane stages all four words before posting the first host record. An interrupted frame cannot leak half a sample set. Continuous frame packing is outside this test.

## Driving pins together

The [transmitter tests](transmitters.py) check every output enable, clock and data field separately from decoding. The TLC5620 program stages four writes, pulses LDAC to update all four channels together, then sends one immediate write. There is no analog voltage measurement. RC6 generates the envelope with a double-width toggle bit. It omits the carrier and optical hardware.

XY2-100 uses four lanes across three groups. Two lanes share the [clock and sync program](firmware/xy-clock.asm). Two more independently read their own positions from SRAM, calculate even parity and drive X and Y on common absolute timestamps. Each burst contains four 20-bit frames followed by a closing rising edge. Flipping parity on X must fail X while Y still decodes. This test covers the digital position stream only.

## Reproduce

Use Python 3.9 or later, curl and Verilator as in the [repository setup](../README.md#reproduce).

```sh
python3 -m interop.fetch
make interop
python3 -m interop.run --only sdcard_sd --check
```

The [fetcher](fetch.py) checks [pinned source digests](decoders.sha256) before the [harness](rig.py) runs the upstream sigrok decoder logic. Microwire is decoded twice in sequence, first into bus bits and then into EEPROM commands. The TDM adapter reads channel declarations from the class because the instance uses the same name for a slot count. No decoder source is edited.

The CI artifact `protocol-expansion` includes eight example images, their corresponding traces and the report from `build/interop`. Each trace stores [clock, value] changes for the external stimulus, output and output enable, plus parsed host records. The trace starts immediately after START. The report records each image and trace digest. The examples cover selected bursts or a representative session. Run the suite to repeat every case.

These checks exercise ideal sampled digital pins. They do not establish electrical compatibility, complete protocol conformance or physical board operation. The [bounded compiler certificates](../docs/timing-certificates.md) apply to a separate class of reaction handlers.
