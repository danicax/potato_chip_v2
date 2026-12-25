# A faster reply and a two-wire handshake

The [layout candidate](../v2/rtl/reaction.sv) stays frozen. This experiment
applies [a patch](events.patch) in a separate build directory. It tests two
general timing primitives that firmware alone could not provide on four
scheduled lanes.

## Why these changes

* **Shift after capture.** The local rule produces its first SPI reply in
  three clocks. At six clocks per bit the original shifter waits until the
  opposite edge to start the next bit. That leaves no full setup clock
  on most byte values. Advancing after capture fixes that problem for peers
  that allow the data line to change between captures. A peer that requires
  changes only at the opposite edge must keep the original mode.
* **Hold while asserted.** A serial profile can emulate ACK by driving two
  inputs from REQ. It raises a sticky abort when the peer completes a legal
  handshake, has finite hold time and can fail when the inputs are skewed.
  Reusing the synchronized request as the qualifier avoids the second wire
  and holds ACK until release. A peer must keep REQ asserted through ACK.
  A withdrawn request can still produce a late ACK. The optional filter
  suppresses a one-sample pulse and costs two additional clocks.

## Programming the experiment

The 128-bit reaction section is little endian. Bit 103 selects a one-bit
local rule with no inactivity timeout and a single request input on CK.
The tested ACK profile is open drain. Its data and select field indices
still have to be valid and distinct, but their input levels are ignored.
Bit 104 advances the reply shifter after a capture. The two options are
mutually exclusive. Both are zero in every production image. The production
decoder rejects the experimental bits. Only the experiment's image helper
sets them. See [the runner](events.py) for byte packing and the equivalence
check with both bits tied low.

## Reproduce

From the repository root, run the following with the tools described in
[the physical guide](../physical/README.md) and the patch utility on PATH.

    make protocols
    make events
    python3 -B -m experiments.events --output build/events-rtl.json

The last command skips cell mapping. The first two regenerate the reports in
the build directory. The [SPI](../evidence/spi.json) and
[handshake](../evidence/handshake.json) reports are controls. The
[experiment](../evidence/events.json) records the image and source hashes,
all four SPI modes, all 256 byte values, four offsets, periods of six and
eight clocks, and zero or eight idle clocks. Every one of 16,384 transfers
passed the digital setup and hold checks. All 240 interrupted six-clock
transfers recovered on the next selection. The held profile completed
513 consecutive handshakes in three clocks per edge and held ACK through
512 clocks without a false abort. These are individual profiles.

The extra logic costs 1,171 µm² over Extended with three groups.
[Pre-layout timing](../evidence/events-timing.json) has negative hold
slack and 48 electrical violations per corner. The [pin timing bounds](../evidence/events-windows.json)
also need physical review. Legacy-mode equivalence covers the reaction block
with the new modes disabled. Promoting the experiment requires full-system
qualification, layout, extracted timing and external pin checks.
