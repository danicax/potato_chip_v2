#!/usr/bin/env bash
set -eo pipefail
here=$(pwd -P)
export ROUTE=$(cd "$1" && pwd -P)
cd "$HOME"
source tools/squashfs-root/entrypoint >/dev/null
export V2_PDK="$HOME/pdk/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l"
cd "$ROUTE"
sha256sum --quiet -c source.sha256
echo '9ae27027cd02595e28310e84bd95eb689d11a9b7268896953bb7b1c9f650e269  runs/wokwi/47-openroad-detailedrouting/tt_um_lanes.odb' | sha256sum -c -
cd "$here"
test ! -e edit.log
openroad -no_init -no_splash -exit -threads 3 repair.tcl >edit.log 2>&1 || { tail -15 edit.log; exit 1; }
test -f rerouted.drc && test ! -s rerouted.drc
grep -q 'Found 0 net violations.' edit.log
grep -q 'Found 0 pin violations.' edit.log
test "$(grep -c 'All shapes on net .* are connected.' edit.log)" -eq 2
sha256sum repair.tcl run.sh rerouted.* tt_um_lanes.* edit.log > results.sha256
cat results.sha256
