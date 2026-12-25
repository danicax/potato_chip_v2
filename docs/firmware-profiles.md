# Fast SPI and two-wire request/acknowledge in firmware

The registered G3 and the original Extended G3 can run these images without an RTL change. Load one protocol at a time. Run `make profile-images` to generate the assembly and binaries under `build/fast-profiles/images`. Load the complete binary through the [normal host port](programming.md#boot-and-status). Both programs use ordinary lanes. Read lane diagnostics with command 70. Serial status 77 is inactive for these images.

## Six-clock SPI

The example answers an eight-bit command with its XOR against A5. Use `spi6-mode0.bin` through `spi6-mode3.bin` for modes 0 through 3. The [generator](../v2/fast_profiles.py) also accepts a different XOR byte through `spi_image(mode, xor=...)`.

| Signal | UIO pin |
|---|---:|
| MOSI | 0 |
| SCLK | 1 |
| Active-low CS | 2 |
| MISO | 3 |

This version is for a **synchronous controller with a fixed schedule**. At a 48 MHz chip clock, SCLK is 8 MHz. Assert select three chip clocks before the first leading edge. Send the command and reply MSB first with three clocks per half-bit, no pauses and twelve or more idle clocks between frames. Use the tested phase relationship for MOSI. In particular the software reads during the leading half-cycle. A free-running controller, jitter or a pause may violate that relationship. Use the regular serial engine at eight or more chip clocks per bit for a varying bit period within its timing contract.

Each 520-byte image uses two single-lane groups for the same transfer. The first watches CS and releases MISO independently of the data program. The second timestamps selection, advances a six-clock deadline, checks SCLK and prepares the reply MSB from the seventh accumulated bit. A missing leading edge at the deadline returns control to the selection loop. The two groups share the output, with the release group taking priority.

The [tests](../v2/profile_eval.py) check all four modes, all 256 commands, four starting offsets and all 15 interruption boundaries. Streams cross the 16-bit timer rollover. Each interrupted command is followed by a fresh transfer without resetting the chip. The peer checks setup, capture, hold, drive and release. A deliberately inserted six-clock pause produces wrong data in 112 of 128 trials, even with healthy lane status. Do not use this profile for a pausing peer.

## Four-phase request/acknowledge

REQ is UIO 1. ACK is an open-drain output on UIO 3 and requires a pull-up. Hold REQ high until ACK goes low. Drop REQ and wait for ACK to release before issuing the next request. No second copy of REQ or serial clock is needed.

| Image | Response and release | Use |
|---|---:|---|
| `ack.bin` | 4 clocks each | Stable request signal |
| `ack-filtered.bin` | 9 clocks each | Reject isolated pulses of one to three clocks on either phase |

The 33-byte fast image uses a wait and drive on each transition. The 73-byte filtered image checks the first matching sample and three more consecutive samples before changing ACK. Neither image has the serial inactivity timer. Tests include 513 consecutive transfers, 65,540 clocks of sustained request, reset and disable during a pending and an active reply, and glitches during idle and sustained ACK.

Withdrawing a request before ACK violates the contract. The fast version can still acknowledge a one-clock pulse. The filtered version can acknowledge a four-clock pulse even after withdrawal. The simulations model the digital interface. They cannot determine an external pull-up's rise time or an asynchronous input's metastability probability.

Run `make profile-eval` to replay both versions of the chip. [Full results](../evidence/fast-profiles.json) record the clean cases and the deliberate failure controls.
