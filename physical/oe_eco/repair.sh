#!/usr/bin/env bash
set -eo pipefail
here=$(pwd -P)
export ROUTE=$(cd "$1" && pwd -P)
cd "$HOME"
source tools/squashfs-root/entrypoint >/dev/null
export V2_PDK="$HOME/pdk/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l"
cd "$ROUTE"
echo '9bc2b53336a12e7bcf64d2504ac7a69b7bcd69c79b7d487a2a63b2d38a49c929  source.sha256' | sha256sum -c -
sha256sum --quiet -c source.sha256
echo 'f9b2b8975e1b954e59e9929d27a8c43a508068ddb6ec86857b7f6f99767d8d94  runs/wokwi/45-openroad-resizertimingpostgrt/tt_um_lanes.odb' | sha256sum -c -
cd "$here"
export GUIDED=$(cd "$2" && pwd -P)
cd "$GUIDED"
echo '17678a5c699e6c6d30d45e57166bc4d79d7a343ae91749110b3c3fd408e0fc5b  clean.odb' | sha256sum -c -
cd "$here"
test ! -e edit.log
openroad -no_init -no_splash -exit -threads 3 repair.tcl >edit.log 2>&1 || { tail -15 edit.log; exit 1; }
test -f rerouted.drc && test ! -s rerouted.drc
grep -q 'Found 0 net violations.' edit.log
grep -q 'Found 0 pin violations.' edit.log
test "$(grep -c 'All shapes on net .* are connected.' edit.log)" -eq 2
sha256sum repair.tcl oe_guard.tcl repair.sh rerouted.* tt_um_lanes.* edit.log > results.sha256
cat results.sha256
