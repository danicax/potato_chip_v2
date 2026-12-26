# Six protocols after the hardware freeze

**6 of 6 digital roles passed** in registered checkpoint 10 RTL. The same executable handled every message for each role. Only the initial data changed. All 20 messages used one ordinary lane, with the reaction engine disabled. These tests measure firmware flexibility. The [last-bit experiment](../docs/field-comparison.md) separately measures what the reaction engine adds.

[Rules at commitment](https://github.com/danicax/potato_chip_v2/tree/bb145f6782999b2d85b4cda1d80dfcd0443db50d/blind) · [timestamped Actions run](https://github.com/danicax/potato_chip_v2/actions/runs/51964809564) · [draw](draw.json) · [machine-readable results](results.json)

| Role and executable | Chip clock | Wire contract | Messages | Words / image bytes |
|---|---:|---|---:|---:|
| [Modified Miller transmitter](firmware/miller.asm) | 3.392 MHz | 106 kbit/s, low pulse for ¼ cell | 2 | 28 / 636 |
| [Morse keyer](firmware/morse.asm) | 1 kHz | 100 ms dot, 300 ms dash | 2 | 16 / 588 |
| [ST7735 display controller](firmware/st7735.asm) | 48 MHz | 4 MHz SCLK within a byte | 2 | 21 / 608 |
| [Qi signal strength transmitter](firmware/qi.asm) | 128 kHz | 2 kbit/s differential biphase | 8 | 59 / 760 |
| [AM230x sensor](firmware/am230x.asm) | 1 MHz | 30 µs turnaround, 40-bit reply | 2 | 40 / 684 |
| [SAE J1850 VPW transmitter](firmware/sae_j1850_vpw.asm) | 1 MHz | 1×, 64 or 128 µs symbols | 4 | 39 / 680 |

The public workflow started at 14:59:50 UTC on 26 December 2026. The chosen [quicknet round](https://api.drand.sh/v2/beacons/quicknet/rounds/35164680) was due at 15:03:24. Two relays agreed on the signature. The draw hashes it locally and does not independently verify the beacon's signature. All six choices and their payloads were [published](https://github.com/danicax/potato_chip_v2/commit/faba08d) before the RTL trials. No redraws, partial results, decoder warnings, failed controls or RTL fixes occurred in this round.

The random assignment was blind. The implementer knew V2 and read the pinned decoders. Claude reviewed the draw from the programmer's guide and suggested framing and timing checks. We chose roles, rates and payload mappings after selection. The independent component is the upstream decoding logic. This was not an independent-author trial or a uniform sample of all industrial protocols.

## What the peer saw

* **Miller** sends two four-byte strings, least significant bit first between start and end zeros. It suppresses a pulse after a one when the next bit is zero. This exercises line coding only.
* **Morse** maps each byte modulo ten to a digit. The two words read `9873` and `9324`. The lane indexes a digit table and times the gaps. This deliberately uses a very slow simulated chip clock.
* **Display** takes X modulo 128 and Y modulo 160, then two RGB565 bytes. It selects a one-pixel window, writes the pixel and ends with NOP. The test assumes an initialized panel. Each bit takes 12 clocks, with nine extra clocks per byte boundary.
* **Qi** uses each byte as the [signal strength](https://www.wirelesspowerconsortium.com/media/fxqpba3o/qi-v13-comms-protocol.pdf#page=118). Firmware adds header 01, XOR checksum, odd parity and start/stop bits after 16 preamble ones. The decoder sees the [digital modulation](https://www.wirelesspowerconsortium.com/media/mxdjdezs/qi-v13-comms-physical.pdf), with no coil, charging or negotiation.
* **Sensor** maps each big-endian pair to humidity modulo 1,001 or temperature magnitude modulo 400, in tenths. The temperature keeps the input sign bit. The firmware sums four bytes and drives only zero or high impedance. The [AM2302](https://www.aosong.com/uploadfiles/2025/04/20250417105409216.pdf#page=5) observer read 38.5% at −19.8 °C and 53.0% at −32.4 °C. These are synthetic readings.
* **VPW** uses each pair as the two engine-speed bytes of a simulated mode 41, PID 0C reply. Firmware computes CRC-8/SAE-J1850 before transmission. The decoder labels the checksum without validating it. Independent polynomial division caught all four final-bit inversions, each made with a legal pulse width. No electrical transceiver, arbitration or diagnostic session was modeled.

### Separate reactive test

The same sensor image responded 30 µs after each of five different request releases. The test includes a request spanning the 16-bit timer wrap. It checks the reported request width and host timestamp, every response edge, final release, decoded fields and checksum. The sensor stayed silent for idle, a 999 µs pulse and a line held low for the whole test. This is one request per boot with an ideal pull-up. The peer supplies the input before the reply. It does not feed output back to the sensor during transmission. It does not test repeated measurements, analog rise time, or stuck-low recovery after a counter wrap.

### Additional stress run

After scoring, we varied the first payload byte through all 256 values per role and drove independent noise on every unused protocol input. Each image kept the scored executable. These [1,536 generated messages](stress.json) are separate from the public draw. The initial sensor test failed because the observer compared an entire port with 1 when checking idle on a single line. Masking the resolved bus to SDA fixed the judge. The noisy run then passed across all six roles with unchanged firmware and RTL. The full output-enable mask is still checked, so an unintended driver on another line fails the test.

## Reproduce

Use Python 3.9 or later, curl and Verilator as in the [repository setup](../README.md#reproduce).

```sh
python3 -m blind.draw | diff -u blind/draw.json -
python3 -m blind.fetch_decoders
make blind
make blind-stress
```

The optional `python3 -m blind.fetch` cross-checks the round again. The decoder download pins a source revision and eight file digests. The [sigrok shim](../evals/field/srd.py) runs the upstream Python logic unchanged. The [runner](run.py) checks the generated RTL digest before host loading and rejects late execution, fault or record loss. A fresh image includes a full 512-byte data section, even for a single payload byte. Program words include HALT. No edge timestamps are supplied to the lane.

Each result includes an image and trace digest. [The judge](judge.py) checks timing and ownership separately from decoding at one sample per real simulated clock. Every message must reject another payload's expectation, a one-clock shift and an extra driver. Those 60 controls plus the four VPW corruptions make 64 rejections. These are exact digital contracts. The controls are intentionally stricter than many receivers.

The CI artifact `blind-and-timing` includes the `.bin` files, traces and report from `build/blind`. Trace entries are [clock, value] pairs beginning at clock zero after START. They record external stimulus, output data, output enable and host reads. Clock rates vary by role. There is no time rescaling. None of these six cases establishes board operation, full protocol conformance, timing at all corners, or simultaneous service.
