#!/usr/bin/env bash
# Prepare a new output from the selected joint trial. Run inside the IHP guest.
set -eo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd -P)
base=$(cd "$1" && pwd -P)
trial=$(cd "$2" && pwd -P)
mkdir "$3"
out=$(cd "$3" && pwd -P)
mkdir "$out/edit"
cd "$out/edit"
cp "$trial"/{hold.sh,hold.tcl,threshold-ps,rerouted.*,tt_um_lanes.*,edit.log,results.sha256} .
sha256sum --quiet -c results.sha256
bash "$repo/physical/oe_eco/finish.sh" "$base" >"$out/finish.log" 2>&1
date -u
cd "$repo"
export PYTHONDONTWRITEBYTECODE=1
bash physical/oe_eco/measure.sh "$out/edit/finish" "$out/checks" >"$out/measure.log" 2>&1 &
load_pid=$!
cd "$HOME"
source tools/squashfs-root/entrypoint >/dev/null
cd "$repo"
python3 -B -m physical.oe_margin_sta "$out/edit/finish" "$out/stress" >"$out/stress.log" 2>&1 &
stress_pid=$!
python3 -B -m physical.joint_grid "$out/edit/finish" "$out/fine" >"$out/fine.log" 2>&1 &
fine_pid=$!
status=0
for pid in "$load_pid" "$stress_pid" "$fine_pid"; do
    wait "$pid" || status=1
done
date -u
exit "$status"
