#!/usr/bin/env bash
# Run inside the prepared IHP guest, from any working directory.
set -eo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd -P)
src="$repo/physical/oe_eco"
base=$(cd "$1" && pwd -P)
mkdir "$2"
work=$(cd "$2" && pwd -P)
if test ! -d "$base/runs"; then
    bash "$src/place.sh" "$base" > "$work/placement.log" 2>&1
fi
for part in guides detour short antenna repair powered; do
    mkdir "$work/$part"
done
cd "$work/guides"
cp "$src/probe.sh" "$src/reroute.tcl" .
bash probe.sh "$base"
cd "$work/detour"
cp "$src"/crossings.{sh,tcl} .
bash crossings.sh "$base" "$work/guides"
cd "$work/short"
cp "$src"/shorten.{sh,tcl} .
bash shorten.sh "$base" "$work/detour"
cd "$work/antenna"
cp "$src"/antenna.{sh,tcl} .
bash antenna.sh "$base" "$work/short"
bash "$src/assess.sh" "$base" "$repo/physical/pin_windows.py" > control.log
cd "$work/repair"
cp "$src"/repair.{sh,tcl} "$repo/physical/oe_guard.tcl" .
bash repair.sh "$base" "$work/antenna"
bash "$src/assess.sh" "$base" "$repo/physical/pin_windows.py" > trial.log
python3 - <<'PY'
import json, re
from pathlib import Path
log = Path("trial.log").read_text()
slacks = re.findall(r"^worst slack (?:min|max)\s+(-?[\d.]+)$", log, re.M)
if len(slacks) != 6 or min(map(float, slacks)) <= 0 or "(VIOLATED)" in log:
    raise SystemExit("pre-fill timing failed")
corners = json.loads(Path("trial/windows/windows.json").read_text())["corners"]
if len(corners) != 3 or any(len(v["pins"]) != 7 or any(
        min(p["turn_on_ns"], p["release_if_held_one_cycle_ns"]) <= 0.35 for p in v["pins"])
        for v in corners.values()):
    raise SystemExit("pre-fill pin margin failed")
PY
cd "$work/powered"
cp "$src"/power.{sh,tcl} .
bash power.sh "$base" "$work/repair"
bash "$src/finish.sh" "$base" > finish.log 2>&1
cd "$repo"
bash "$src/measure.sh" "$work/powered/finish" "$work/checks"
