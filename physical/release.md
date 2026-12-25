# Output release review

**Keep the routed checkpoint out of submission.** Forced release of a high
push-pull response can produce a brief low pulse in the extracted timing
model. This test covers one failure mechanism. It cannot predict the voltage
at a receiver or establish that a manufactured chip would misbehave.

## What the clocked tests missed

A STOP command, reset or deassertion of `ena` on an active reply clears the
profile, disables the engine and copies the driven data to firmware's level
register. At clock boundaries the value is correct. During the handoff the
shifter and mux selector can change before the replacement path is ready.
The enable path includes deliberate delay cells to protect turn-on. That
leaves time for the data pin to dip while its driver is still enabled.

For example, pin 1 starts high in a push-pull echo reply with byte FF.
For STOP at the slow corner, using the middle SDF delay column, it falls at
4.039 ns, recovers at 4.960 ns and disables at 6.696 ns after the block
clock edge. The next sampled value is high. The 921 ps dip disappears from
a trace sampled only once per clock.

The [timed test](release.py) launches 112 cases through the normal host
loader and pin interface on the complete final gate netlist. It exercises
seven pin mappings, both bit orders, high and low replies, and four ways
of releasing the pin. The full-chip stage uses a behavioral SRAM and
zero delay. It records 24 actual register states immediately before and
after the release edge. No register is forced in that run.

A second stage extracts the 277 cells of the output and clock cones. It
uses the 359 corresponding interconnect delays and each cell's SDF paths,
including conditional paths. Combinational logic uses the IHP functional
models. Clocked launch cells reproduce the captured transitions with their
CLK-to-Q delays. Icarus runs generated Verilog specify paths and explicit
wire delays with 1 ps resolution. Every replay checks both stable endpoints.
The three SDF columns within each of three process corners give nine delay
selections per case. They share stimulus and do not represent independent
samples or a statistical failure rate.

[Recorded results](../evidence/release.json) show 168 pulses in 1,008 timed
replays. Pins 1, 3, 5 and 6 were affected in at least one condition. The
longest dip was 965 ps. Neither ordinary deselection nor low replies pulsed
in these tests. As an immediate operational precaution, deassert select,
wait for the output to release and only then send STOP or disable. This
cannot protect an unexpected reset.

This is a digital output-cone replay. Setup and hold are assessed by static
timing separately. There is no analog pulse rejection, pad, external mux,
board or bus model. The replay neither proves safety on other pins nor
covers all relative delay combinations.

## Registered reply candidate

[The candidate](../experiments/registered.py) reuses the seven output level
registers. The shifter's next bit is selected at the register inputs, with
no additional response cycle. All seven mapped data outputs connect directly
to separate Q pins of synchronous flip-flops with inactive asynchronous resets.
The [mapped evidence](../evidence/registered.json) includes 568 common
gate frames, 112 forced and ordinary releases, and 3,082 flip-flops.
Logic area rises from 347,637.604 to 349,154.933 µm², about 0.44%.
The worst ideal-clock setup slack falls from +7.799 to +6.568 ns.
The new map still has −0.632 ns worst hold slack and 16 slew violations at
the SRAM write-mask inputs per corner. Its smallest pre-layout turn-on
bound is +0.033 ns. No routed timing result carries over to this candidate.
Repeat the output cone extraction against the new placement and recheck
the clock, reset and enable paths before considering it for a release.

## Port loading

[The load sweep](loads.py) starts a fresh OpenSTA process for each of 15
load pairs at all three corners. Only the seven data and enable loads change,
before the nominal SPEF is read. The 6 fF / 6 fF point must reproduce all
84 extracted pin arrivals plus the three setup and hold pairs. The 192 and
384 fF data loads are stress probes. Extrapolation beyond characterized
loads is unsuitable for a design rating.

The relative skew test subtracts an adverse delay from the data-before-enable
and one-clock held-release margins. At 6 fF the worst turn-on margin of
349.0402 ps tolerates 250 ps and fails at 350 ps. It is a constraint on
the delay difference at the digital boundary. External package capacitance
cannot be applied directly as a core-port load. The held-release calculation
is conditional on stable data and does not excuse the pulses above.

## Reproduce

Run the following from the V2 checkout with its simulation libraries.
Use the repaired final route directory from the original checkpoint.

    make formal integrated registered-proof
    make release FINAL="$REPAIRED/runs/wokwi/final"
    make registered-gates

Copy the generated `build/registered/timing` directory to the prepared IHP
guest. Run `bash sta.sh` there. In a shell with OpenSTA available run
`python3 -B pin_windows.py . windows --mapped registered-g3` in the same
directory. Bring back `timing.json` and `windows/windows.json` under that
timing directory, then run `make registered-report`. All new results go
under `build`. Run the following on the guest from a copy of the project
root with the extracted route and the same OpenSTA environment.

    python3 -B -m physical.loads "$REPAIRED" /path/to/fresh-output

The [formal guide](../formal/README.md) documents the assumptions. The
dashboard keeps candidate measurements separate from the routed result.
