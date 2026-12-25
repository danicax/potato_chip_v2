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
date -u
nice -n 12 openroad -no_init -no_splash -exit -threads 3 reroute.tcl >edit.log 2>&1 &
pid=$!
while kill -0 "$pid" 2>/dev/null; do
    if [ "$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)" -lt 780000 ]; then
        echo "Low space, stopping only the alternate trial"
        kill -TERM "$pid" || true
        break
    fi
    sleep 12
done
wait "$pid"
date -u
sha256sum reroute.tcl probe.sh alternate.* tt_um_lanes.* edit.log > results.sha256
