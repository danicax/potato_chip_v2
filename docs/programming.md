# Programming the V2 hybrid

The chip boots through the same byte interface as [S13](../chip/MANUAL.md). It has seven protocol pins, three independent groups, up to four scheduled lanes per group, and one 256×32 SRAM per group. One reaction engine uses group zero. An image without section 30 runs in legacy mode. The firmware examples for I²C and UART use ordinary lanes.

## Make an image

```python
from pathlib import Path
from v2.builder import Action, Frame, Rules, compile_profile
from v2.tool import timing

profile = compile_profile(
    frame=Frame(pins=(0, 1, 2, 3), rx_bits=8, tx_bits=8),
    rules=Rules(route=(0x80, 0), matched=Action(xor=0xa5)),
    fallback="lookup", table=[(73*i+41)&255 for i in range(16)],
    lanes=4, earliest_capture=12)
print(timing(profile, period=12))
Path("mixed.bin").write_bytes(profile.image)
```

Requests below 128 return an XOR in hardware. Higher requests execute a firmware SRAM lookup. The entire profile admits a first capture no earlier than clock 12. The host never tells the chip the actual gap on individual transactions. To guarantee four-clock turnaround, cover every command with a local action. The checked builder refuses a four-clock mixed profile.

For a custom fallback, pass the source of [handler.asm](../examples/handler.asm) to `v2.assembly.compile_assembly` with a frame and deadline. Run `python3 -m v2.tool examples/handler.asm --gap 24 --output build/custom.bin`. The checked subset requires an acyclic graph, one receive at entry, and one transmit on every path. It inserts the rearm jump. An unbounded routine receives no timing guarantee. Use `v2.builder.legacy` for the full V1 assembler.

| Assembly form | Function |
|---|---|
| rx.xor A 0x36 | Receive into A and XOR without sending |
| reply.add B B | Add the received value to B, store the result in B and emit its low byte |
| tx.or A 0 | Send A and keep its value |
| rxif A 128 update | Receive into A and jump if a masked bit is set |
| rxld A 15 | Load a 16-bit word indexed by the low four request bits |
| replyld A 15 | Load the word and emit its low byte on arrival |

The ALU functions are add, and, or and xor. RXALU, TXALU, RXIF and RXLD use opcodes 41–44. The transmit flag is bit 14. The V2 mailbox is private to the responder. TAKE, PUT, POST and all eight shared registers retain their V1 meaning. The checked subset also accepts ordinary arithmetic, set, mov, if, goto and labels. The bounded images dispatch lane zero to the handler. Other scheduled lanes run a background loop.

## Check the binary against a board

Use `make certificates` for the local XOR and a two-path firmware program. The [certificate guide](timing-certificates.md) shows how to supply pad, mux, board and peer limits, verify an existing binary and interpret slack. These bounds cover a restricted single-group reaction profile. Ordinary lane applications, including the [six drawn roles](../blind/RESULTS.md), use separate pin tests.

## Wire and timing contract

Pins are DI, serial clock, select and DO in that order. They must be distinct, from UIO 0 through 6. Assert select with the clock at its idle level. The default samples rising edges. Falling-edge profiles invert the clock convention. Hold each command bit stable before its sample. The last sample commits exactly one command. The opposite edges between response samples advance DO. Release select before starting another command.

Use at least 12 clocks idle after START and between frames for the supplied handlers. Keep select inactive during boot. Only one request can be in flight. Aborting before the final input sample has no side effect. A later abort preserves committed state, cancels drive and drains a late reply. A stalled responder can occupy its slot until clear. Poll the sticky status bits. Clear, reload and restart to recover. Each accepted command expects a reply, including a write.

The two input synchronizer stages and the registered response account for three clocks in the local path. The optional filter requires two matching samples of the entire input tuple and adds two clocks. The response must be valid one full clock before peer capture. A wire delay in each direction also consumes setup margin. Check both the first capture and the half-period for every following bit with `v2.tool.timing`. The inactivity watchdog limits long idle intervals under asserted select. It is separate from the first-response budget. Open-drain output uses an external pull-up. An initial released one has no observable drive latency.

With zero additional wire delay, use these minimum even serial periods. The first capture gap is a separate requirement. The clock must also stay within the inactivity timeout.

| Reply width | Direct input | Two-sample filter |
|---|---:|---:|
| One bit | 2 clocks | 4 clocks |
| Two to eight bits | 8 clocks | 12 clocks |

At a two-clock period the filtered input can miss the entire request and still return status 03. Check an observable reply with an external peer. A released open-drain one alone cannot distinguish an accepted command from a missed one.

## Boot and status

For the synchronous host, drive UI with one byte per rising chip edge. Keep UIO 7 low for commands and high for image bytes. Issue 01 to clear, 10 to begin, the complete image as data, and 02 to start. Hexadecimal 77 reads V2 status. The asynchronous host uses F7 under the V1 strobe rules. A late peer cannot rely on the chip detecting every early capture after synchronization.

| Status bit | Meaning |
|---:|---|
| 0 | Reaction mode active |
| 1 | Idle select observed after activation |
| 2 | Pending firmware response, including a cancelled transaction awaiting drain |
| 3 | Missed response budget |
| 4 | Occupied slot or unexpected transmit |
| 5 | Inactivity watchdog expired |
| 6 | Frame ended before completion, including a missed reply |
| 7 | Invalid profile or settings |

Bits 3–6 stay asserted until the engine stops. A normal ready state is 03. The host must also check that start succeeded. An incomplete image can remain stopped without the invalid bit. Reset, clear or deselection disables drive and requires a reload.

## Image format

Section 20 selects initial levels, enables and lane counts. **Leave the reply pin disabled in this section.** For a checked image the enable mask is byte 4, counting from zero. The builder starts with all enables cleared. A conflicting bit could briefly drive the pin at START on the earlier Extended layout even with select inactive. The [registered G3 layout](../physical/oe_eco/README.md) passed the timed regression with that conflict deliberately present. The timing tool checks the image header, encoded framing, enable mask, group-zero schedule, response budget and watchdog. The loader itself accepts raw images that bypass the tool.

Section 30 is optional and contains address zero, count four and these four little-endian words. Duplicate profiles, bad pin maps, missing table preload and malformed settings inhibit start.

| Profile bits | Interpretation |
|---|---|
| 0–11 | Four three-bit pin indices in DI, clock, select, DO order |
| 12–18 | Receive width minus one in four bits, then transmit width minus one in three bits |
| 19–23 | Falling edge, LSB first, active-high selection, open drain, glitch filter |
| 24–31 | Additional firmware wait clocks after synchronized acceptance |
| 32–63 | Route predicate then branch predicate, each a high-byte mask and low-byte match |
| 64–95 | False and true transforms, each a high-byte AND mask and low-byte XOR |
| 96–102 | Two three-bit actions followed by rule enable |
| 103–119 | Reserved zero |
| 120–127 | Nonzero selected-idle timeout |

Each action can add the accumulator, update the accumulator and select the table, in ascending bit order. The fast path acts on the command's low byte. RX instructions see the complete command. A lookup takes its index from the low nibble. A matching store to data word 0–15 updates the corresponding low byte at the SRAM commit edge. A simultaneous lookup reads the old value. The next sees the new value. The loader initializes all eight packed words before enabling table use. Replacing a multiword profile requires stopping the chip.

[Claude's independent vectors](../examples/tidal.json) exercise a 13-bit, falling-edge, LSB-first, active-high selection with a seven-bit open-drain reply, remapped pins and conditional state updates. Run `python3 -m v2.tool tidal --output build/tidal.bin` to generate the image.
