# Extended G3 layout repair

**Release warning.** The [timed release test](../release.md) found a short low pulse on some high replies during forced release. The static results below remain conditional on data stability.

The first route passed its logical and geometry checks. At 48 MHz it had
positive worst setup and hold slack, yet **failed the electrical gate**.
The slow corner showed ten slew violations on write mask bits 11–15 of
SRAMs 1 and 2. Four capacitance violations involved SRAM 1 read bit 31,
SRAM 0 read bit 6 and two internal buffers. One buffered branch had eight
loads against a limit of six. The conservative data-before-enable bound
reached −2.255 ns on the digital output ports.

## Change and verification

[The repair](repair.tcl) holds original cell locations fixed and places
seven non-inverting buffers and 36 characterized delay cells. It separates
the long read and mask wires, divides the overloaded branch with its antenna
cells, increases hold margin at two endpoints and delays all seven enables.
No logic state or program bytes change. OpenROAD reroutes the affected
wires and extracts their parasitics. Checks are repeated after filler insertion.

| Worst bound in ns | First route | Repaired |
|---|---:|---:|
| Setup | +0.0926 | +0.0903 |
| Hold | +0.0166 | +0.0383 |
| Data stable before output enable | −2.2547 | +0.3490 |
| Release if data holds one clock | +18.3497 | +14.4702 |

These use the extracted nominal interconnect and the three characterized
process, voltage and temperature corners in the [physical guide](../README.md).
They cover the digital block boundary. The release calculation relies on the
RTL holding the driven value across release. If data could change on the same
edge as release, the conservative bound would be −6.113 ns. A zero-delay RTL
check cannot exclude internal reconvergence glitches or model the pad, mux,
pull-up and external bus. The minimum setup slack is only about 0.4% of the
clock period. Recheck timing after any placement, library or constraint change.

[The connectivity checker](connectivity.py) reads both flat functional
netlists with Yosys. It collapses only the explicitly allowed new
non-inverting cells and disregards unconnected physical filler and decoupling
cells. Matching all 38,681 net connections and 114,658 terminals checks signal
routing. It does not check power or cell delays. Independent OpenROAD
power-grid checks, LVS, KLayout and the extracted timing runs cover other risks.

## Repeat on the same placement

This script is intentionally specific to one placement. It checks the SHA-256
of the exact route database from step 47. A new full build can produce
different coordinates and names. In that case, re-identify the paths and
select repair points from the new extraction. Do not remove the hash guard.

Use the prepared Linux environment and a fresh working directory containing
the three shell scripts and repair.tcl. Set BASE to the original, complete
route directory and CHECKER to the absolute path of physical/pin_windows.py.

    bash run.sh "$BASE"
    bash assess.sh "$BASE" "$CHECKER"
    bash finish.sh "$BASE"
    python3 -B "$CHECKER" finish post-fill --launches

Check trial timing before running the final two commands. The downstream
flow starts at removal of routing obstructions. It carries over the original
RTL lint and synthesis results, the unchanged floorplan and the measured
repair routing error count. It regenerates filler, RC extraction, timing,
stream-out, LVS, antenna, power connectivity and Tiny Tapeout precheck.
The original route remains a negative control for electrical failures.

On the host, use a directory for each route containing its pin results in
windows/windows.json. Set REPAIRED to the finish directory. From the repository
root, run

    python3 -B -m physical.collect --run-gates "$BASE" "$REPAIRED" "$FIRST_REPLAY" "$FINAL_REPLAY" build/route-evidence

The collector verifies the raw files before emitting [the comparison](../../evidence/route.json)
and [per-pin path bounds](../../evidence/route-windows.json). The full layout
databases stay outside Git. An independent rebuild of the entire layout and
real board testing remain open.
