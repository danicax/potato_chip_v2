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
echo 'b52fe5a5c3824fd87b1a7f5d2803ac9adf8a6a0d858e9531bb096b77f296927f  alternate.odb' | sha256sum -c -
cmp "$ROUTE"/runs/wokwi/45-*/tt_um_lanes.nl.v tt_um_lanes.nl.v
cd "$here"
test ! -e edit.log
openroad -no_init -no_splash -exit -threads 3 crossings.tcl >edit.log 2>&1 || { tail -15 edit.log; exit 1; }
for report in pass*.drc; do test -f "$report" && test ! -s "$report" || exit 1; done
sha256sum crossings.* pass0.odb pass0.drc edit.log > results.sha256
