# Physical experiments at 48 MHz

**Current candidate.** [Checkpoint 10](oe_margin/joint.md) keeps the registered G3 logic and relocates two of 30 additional cells to preserve setup timing on an SRAM path. Start with the [registered route](oe_eco/README.md), apply the [four-delay edit](oe_margin/README.md), then use its post-fill timing reports to reproduce checkpoint 10. All three stages depend on the recorded placement.

**Hold stress.** The [uncertainty sweep and timing trials](oe_margin/README.md) compare three edits with identical RTL, clock constraints, firmware and interface. The four-delay version has separate [post-fill evidence](../evidence/hold-final.json) and a [repeat run](../evidence/hold-rebuild.json).

**Earlier Extended layout.** The [timed release test](release.md) found a short low pulse on some high replies during forced release. The static results below for that layout remain conditional on data stability.

The independent variable is the complete production design, including the image and
record interface, one real SRAM macro per group, queues and the seven protocol pins.
The four V2 variants each have a one-, two- and three-group configuration. The
three S13 controls are freshly mapped with the same settings. Only the three-group
control matches the group count of the V1 entry.

## Routed result

A [fresh build from the published tag](rebuild.md) reproduced both layouts on the same VM, including the forced-release failure.

The first complete Extended G3 route failed electrical checks despite positive
clock slack. The [placement-specific repair](eco/README.md) closed the
electrical limits and output turn-on timing. The repaired layout passed
[the paired audit](../evidence/route.json), including the ten Tiny Tapeout
prechecks. The full layout artifacts remain in local storage. The pre-layout
sweep below provides comparison data across variants.

## Reproduce the sweep

Use Python 3.9+, Yosys with ABC on PATH and the IHP CMOS5L typical cell library.
Set V2_LIB to the absolute path of sg13cmos5l_stdcell_typ_1p20V_25C.lib or place
that file at .tools/sg13cmos5l_typ.lib. The archive records the exact library hash
and Yosys version. No V1 checkout or old build files are required.

    python3 -B -m v2.physical sweep
    python3 -B -m v2.physical timing build/physical/sta
    cd build/physical/sta
    bash sta.sh
    python3 -B pin_windows.py . windows --mapped extended-g3 --launches

The timing directory can be copied to a separate Linux system. It needs Python 3,
OpenSTA on PATH and V2_PDK set to the CMOS5L PDK directory containing libs.ref.
The original prepared guest also supports running without environment overrides.
Its pinned PDK version is e73adb4045731ddec21634146d536380057f6a26.
Activate the OpenSTA shell before the pin check. On the prepared guest, source tools/squashfs-root/entrypoint from the guest home first. Use a fresh destination for each timing package. The package checks the generated
Verilog and every netlist against the sweep. Route and sweep use the same code
to generate the fixed SRAM wrapper. Each macro is named explicitly so that its
power strap and placement configuration cannot depend on an elaborator's naming.

To check all three reports without rerunning synthesis, call this from the repository root.

    python3 -B -m v2.physical audit
    python3 -B -m v2.physical audit --report build/physical/results.json --timing build/physical/sta/timing.json --windows build/physical/sta/windows/windows.json
    python3 -B -m unittest tests.test_physical

The first command checks archived data. The second checks a fresh local run.
The audit links each result to the chosen RTL, netlist, constraints and typical
library. It verifies coverage and provenance, and deliberately retains timing
failures. The SHA-256 values of raw logs identify files produced in the timing
directory. Absolute directories in OpenSTA logs may differ on a second computer.

## Interpreting the figures

The synthesis numbers are standard-cell areas in square micrometres. The estimated
total adds 416.64 × 118.78 µm per SRAM based on the IHP LEF. No clock tree, filler
or physical repair has been applied. ABC reports a logic delay estimate during
mapping. Use the separate three-corner OpenSTA report for paths including actual
SRAM timing, clock uncertainty of 0.25 ns and 4.1666 ns external I/O delays.
Its clock is ideal. All hold, load and slew failures remain visible. These are
inputs to physical design. A passing routed result requires separate evidence.

## Data and output-enable timing

The separate pin check compares the latest data path to the earliest enable
assertion on each pin. Turn-on slack below zero means the design may enable the
driver before its value is stable. The release check compares the earliest data
change to the latest driver turn-off, once for same-edge transitions and once
assuming a full clock of data hold after release, with uncertainty deducted.
The one-cycle figure only applies if a separate functional check establishes
that hold time for the transition in question.

The mapped archive covers all seven pins at each corner and adds three
launch-specific comparisons. The firmware paths start at each pin's level and
enable registers. The two fast paths start at the registered reply enable and
the selected shifter endpoint, bit 7 or bit 0. Opposite path extrema can be
mutually exclusive. Treat negative margins as a reason to investigate a mapped
or routed implementation. They do not establish an actual electrical glitch.

The three-group Extended map has negative fast turn-on bounds on all pins in
every corner. The worst margins are −0.365 ns for MSB first and −0.342 ns for
LSB first. Across all potential launch paths the minimum is −1.276 ns, including
configuration paths. The paired audit repeats that check on the two routed netlists.
This experiment only measures the digital macro boundary. Its pad and board
margins must be budgeted separately.

After hardening, copy pin_windows.py separately to the guest. Point it at the
fresh route without changing that package. It will read the final netlist and
nominal SPEF, signoff SDC and three sets of PDK libraries. The arguments below
are relative to the guest directory containing the route and sidecar script.

    python3 -B pin_windows.py route route-windows
    python3 -B pin_windows.py route route-launches --launches

Run both checks. If synthesis renames the launch registers, the second check
stops and the name mapping must be reviewed. A route with an unsafe ordering
bound requires timing repair or a verified reason the transitions cannot occur.

## Generate and harden a layout

    python3 -B -m v2.physical bundle build/physical/route --name extended --groups 3

The output is a standalone, source-only Tiny Tapeout project with a manifest.
It uses the 8×4 CMOS5L tile allocation. Run the following from the copied package
in a new directory on the prepared IHP guest. Keep the log outside the package.

    bash harden.sh > ../v2-layout.log 2>&1

The launcher expects LibreLane in the guest's tools/squashfs-root, the IHP PDK
under pdk, tt-support-tools revision 12165dff23cd60063b3680e42f4ac758f5503a9c
in support, and Python environments env and check under the guest home. It runs
the Tiny Tapeout hardening flow, checks the two final supply nets with OpenROAD
and runs Tiny Tapeout precheck, including KLayout DRC. The final audit also
checks the GDS, LEF and netlist input hashes, extracted paths, resolved 20.833 ns
timing constraints across three corners, LVS, antenna and routing counts. A launch
failure, missing report or any non-positive setup or hold slack is a failed gate.
The 16.666 ns placement target is intentionally tighter than the 48 MHz signoff
period. Do not interpret the exported placement SDC as evidence of 60 MHz.
The route audit still requires follow-up for data versus output-enable ordering,
gate replay and an independent clean rebuild.

## Source provenance

The recipe derives from the S13 layout inputs in potato_chip at 6c2cdc7. Its
original, placement-specific repair step checked signatures for one exact routing
database. V2 omits that step and all V1 routing databases and netlists. Any
physical repairs must be established afresh with V2 timing reports.

The SRAM power integration derives from the [Tiny Tapeout SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/tree/15ac9bc8560384d1ca7b24e5df0b7b82357d98db)
with the existing split-supply adjustment for the IHP SRAM. The generator
specializes the assertion for 15 array stripe pairs per installed macro and
keeps the original validated locations for those macros. The PDN code retains
its notices and the Apache 2.0 license in this directory.

## Verify the final gate netlist

After the route audit and pin analysis, run the following on the host with
the same cell models used for the mapped gate matrix. Keep the final
functional netlist, route audit and extracted windows from a single run.

    python3 -B -m physical.review route/check/route.json \
      route/runs/wokwi/final/nl/tt_um_lanes.nl.v \
      route-launches/windows.json build/route-review.json

The review checks netlist and constraint hashes, all pin domains and all
three corners. It replays the same 568 frames used in the gate matrix with
behavioral SRAM. The pin summary retains negative turn-on bounds for review.
A successful digital replay provides no delay or pad model. An independent
clean rebuild and resolution of any negative margins remain separate gates.
