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

# Input filtering on a real 48 MHz sensor

The [sensor experiment](sensor.py) builds the complete three-group Extended top
with [a selectable four-sample filter](filter.sv). One spare bit in the
lane-count byte selects it for all seven protocol pins. This encoding is
specific to the three-group experiment. It leaves the host strobe unchanged.
The first synchronizer flop still feeds only the second. Each pin changes
its qualified level only after four equal samples. The production image and
[the original design](../v2/rtl/tt_lanes.sv) leave this feature out.

At 48 MHz the peer runs 100 kHz and 400 kHz transactions. The 20 full
conversations cover register reads, signed sensor data, foreign addresses
with explicit alarm state and a sequence of changing readings. Each
conversation is reset and loaded over the real host interface. Trials invert
what the receiver sees on one line. The peer and the judge still see the
resolved open-drain bus. Host records, diagnostic flags, drive levels and
drive windows are checked in addition to final data.

For each conversation, each wire and each pulse length, six sites are at
least six clocks from an edge on the clean wire and six are near transitions.
The same raw trace determines sites for every design. The 1,940 bypass
traces match the production control byte for byte. All clean runs pass.
Filtering reduces the smallest clean reply margin from 28 to 25 clocks.
It adds 22 flops and 1,386 µm² of mapped logic. The [timing estimate](../evidence/filter-timing.json)
has negative hold slack and 32 electrical violations per corner before layout.

The [initial sweep](../evidence/sensor.json) found four failures near edges
with the filter enabled for pulses of one to three clocks. All four were SCL
pulses just after the clock fell, with SDA falling one clock after SCL.
The delayed clock made a data transition look like START. The
[firmware experiment](start_guard.py) adds a five-clock wait after the
SDA transition before testing SCL. It changes the delay field of an existing
instruction. The program has the same length.

The [guarded sweep](../evidence/start-guard.json) uses the original positions
and a second random draw on the same conversations. Each draw passed all
1,440 short-pulse tests. A four-clock pulse meets the filter threshold.
On stable lines 113 of 240 original and 125 of 240 second-draw tests failed
at this width. This is a measured limit of this setting.

Run the following from the repository root. The last command uses the same
cell library as the main mapping sweep. To reproduce OpenSTA, use the
procedure in the [physical guide](../physical/README.md) with the filter
netlist in a filter-g3 subdirectory and its SHA-256 in maps.json.

    make sensor-stress
    make sensor-map

This is a sampled digital stress test. Longer pulses can be indistinguishable
from valid signals. These results do not transfer to faster firmware or
establish analog noise margins.
