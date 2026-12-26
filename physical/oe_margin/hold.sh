#!/usr/bin/env bash
# Arguments are the registered BASE, powered stage, threshold and a fresh trial directory.
set -eo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd -P)
export ROUTE=$(cd "$1" && pwd -P)
export POWERED=$(cd "$2" && pwd -P)
export THRESHOLD="$3"
case "$THRESHOLD" in 50|60) ;; *) exit 2 ;; esac
mkdir "$4"
dest=$(cd "$4" && pwd -P)
cd "$HOME"
source tools/squashfs-root/entrypoint >/dev/null
export V2_PDK="$HOME/pdk/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l"
cd "$ROUTE"
echo '9bc2b53336a12e7bcf64d2504ac7a69b7bcd69c79b7d487a2a63b2d38a49c929  source.sha256' | sha256sum -c -
sha256sum --quiet -c source.sha256
cd "$POWERED"
echo '7b1185705ec192f529a0b26e41fa5b56e91c173f8e5aa30b1a93408d4d1e35cf  rerouted.odb' | sha256sum -c -
cd "$dest"
cp "$repo"/physical/oe_margin/hold.{sh,tcl} .
printf '%s\n' "$THRESHOLD" > threshold-ps
nice -n 12 openroad -no_init -no_splash -exit -threads 3 hold.tcl >edit.log 2>&1 || { tail -15 edit.log; exit 1; }
test -f rerouted.drc && test ! -s rerouted.drc
grep -q 'Found 0 net violations.' edit.log
grep -q 'Found 0 pin violations.' edit.log
test "$(grep -c 'All shapes on net .* are connected.' edit.log)" -eq 2
sha256sum hold.tcl hold.sh threshold-ps rerouted.* tt_um_lanes.* edit.log > results.sha256
bash "$repo/physical/oe_eco/assess.sh" "$ROUTE" "$repo/physical/pin_windows.py" > trial.log
cat trial.log
