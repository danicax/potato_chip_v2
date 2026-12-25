# V2 reaction-unit checks

Run `python3 -m formal.check --output evidence/formal.json` with Yosys on the
path. Each harness first has to reject a single injected fault in a temporary
copy of the RTL. A timeout, missing assertion, tool failure or unrecognized
result fails the run. The original design then has to pass the same assertions
for the specified number of rising edges. Logs and counterexample waveforms
are under `build/formal`.

| Check | Steps | Inputs and property |
| --- | ---: | --- |
| Ownership | 12 | Arbitrary clear, activation, synchronized pins and firmware responses. Check release after reset and deselection, exclusive output selection over valid static pin maps, and no active-high open-drain drive. |
| Echo | 36 | Every byte, either edge, bit order and select polarity. Check drive timing, sampled bits and release at any abort point in one unfiltered frame. |
| Cancel | 15 | Accept, then deselect or exhaust the budget. Drain a symbolic late answer in four possible slots, then issue a fresh request. |
| Mirror | 62 | Two full replies to a symbolic index. A store coincident with the first request must only affect the second. Vary both addresses, the written byte and an unrelated store. |
| Preload | 12 | Vary reset, image restart, address and write enable. A table profile is valid exactly when all eight packed words have been loaded since the last clear. |
| Filter | 22 | Reject one isolated sample glitch across the three synchronized inputs. Check the next sustained one-bit request and its reply. |
| Timeout | 14 | With select held active after a one-bit request, release on the fifth quiet clock and suppress subsequent edges until deselection. |

These checks cover the default extended unit at its synchronized sample boundary.
Only harness counters and scoreboards have initial values. The DUT must reset
its own state. The bounds and frame shapes above limit the claim. These checks
do not establish whole-chip timing, arbitrary firmware behavior, asynchronous
pad tolerance or unbounded liveness.

## Integrated clocked properties

Run `make integrated` for [the top-level checks](integrated.svh) and
`make registered-proof` for [the port-bank checks](release.sv). Yosys
runs a base case and temporal induction. Proof depth here is an induction
parameter. A successful induction step extends the invariant to arbitrarily
many clock edges under the stated assumptions.

The [integrated run](../evidence/integrated.json) inserts the same six
assertions inside each complete Extended G3 top-level RTL design. It keeps
the loader, processors and pin controls. The first clock requires reset.
Three SRAM black boxes are replaced by unrestricted read values each
cycle, so the properties cannot depend on a particular program or a
correct SRAM model. The assertions check the following invariants.

1. Running and loading an image are mutually exclusive.
2. After clear the chip stops and turns off every output enable.
3. A stopped chip never drives the bidirectional pins.
4. An enabled engine-owned pin carries the engine's reply bit.
5. Output enables on engine-owned pins match the engine's drive request.
6. Data sampled on either side of a driven-to-disabled transition agrees.

A stuck enable on pin 7 must produce a counterexample in each build.
A second proof uses the registered port bank and reaction engine with
a static symbolic profile, arbitrary synchronized inputs and firmware
responses. It models legal firmware float semantics and prohibits loading
while running. Four assertions check clear, drive, reply and release.
Both a bad clear and a wrong next reply must fail.

These are digital, single-clock safety properties. They say nothing about
arbitrary firmware correctness, SRAM data integrity, electrical timing,
between-edge hazards or analog pins. Both top levels pass these assertions.
The [delay-aware study](../physical/release.md) explains why the original
design still fails a forced-release test.
