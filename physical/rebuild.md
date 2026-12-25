# Rebuilding the archived route

The [comparison](../evidence/rebuild.json) starts from a clean clone of
[v2-routed-04](https://github.com/danicax/potato_chip_v2/tree/v2-routed-04).
It tests repeatability on the **same prepared VM, tools and PDK**. It does
not establish reproducibility across environments or validate a manufactured
chip. The registered reply experiment has a different RTL hash and requires
its own physical build.

## What was compared

| Output | Comparison |
| --- | --- |
| Source bundle | Identical manifest and all listed source files |
| 12 intermediate databases | Exact bytes from the power grid through detailed routing |
| ECO input and repaired database | Exact bytes at both mandatory checkpoints |
| Final netlist, LEF, DEF and ODB | Exact bytes for both layouts |
| Final GDS | All bytes except BGNLIB and BGNSTR timestamps |
| Nominal SPEF and three SDF files | All bytes except the single date header in each file |
| Geometry, power, LVS and timing | Rerun raw audits on both paths, compare measured counts and slack |
| Data and output enable | Recompute every port, launch domain and corner on the repaired layout |
| Functional behavior | Repeat 568 gate frames over 133,693 clocks |
| Forced-release hazard | Compare all nine waveforms over 112 releases each, including pulses |

The first, unmodified flow must fail the electrical audit in the same way as
the archived adverse control. The checks require ten slew violations, four
capacitance violations and one fanout violation. A different error stops the
comparison. The repaired flow must complete successfully. KLayout supplied
the geometry precheck. The flow did not report a separate Magic DRC count.

Matching an adverse result is useful. The repaired layout still produces
the [forced-release counterexample](release.md). A repeatable layout is
not sufficient for submission. The original evidence files describe the
state at the time they were collected. This comparison is a separate record.

## Repeat

Use a fresh clone at the tag above for `make bundle`. Copy only the resulting
source package to an empty directory on the prepared Linux guest. Use the
[physical build procedure](README.md) and save the log outside the package.
The original flow will end with the known slew count error. Check the full
report. Verify step 47 with the placement-specific [repair procedure](eco/README.md).
If the hash changes, stop and review the placement.

Run the ECO scripts from a separate empty working directory. Keep the source
package as the first route and the ECO folder with `finish/` as the second.
Run the final pin measurement from the ECO directory.

    mkdir final-pins
    python3 -B "$CHECKER" finish final-pins/windows --launches

For the comparison use the newer V2 checkout containing this reviewer.
Preserve the two original archives and two independently generated directories,
including their raw checks. The paths are local research artifacts and are
not bundled with Git. With Icarus, Verilator and the matching IHP models
installed, run the following.

    python3 -B -m physical.rebuild "$ARCHIVED_BASE" "$ARCHIVED_ECO" "$NEW_BASE" "$NEW_ECO"

The reviewer checks the source and database guards, measures file equality,
audits the original and repaired routes, then runs the gate and release tests.
The result is written to `build/rebuild.json`. An exit status of zero means
the comparison succeeded, including replication of the release hazard.
