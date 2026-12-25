#!/usr/bin/env bash
# From the repository, supply the finished route directory and a fresh output.
set -eo pipefail
repo=$(pwd -P)
finish=$(cd "$1" && pwd -P)
mkdir "$2"
out=$(cd "$2" && pwd -P)
test -s "$finish/check/route.json"
cd "$HOME"
source tools/squashfs-root/entrypoint >/dev/null
cd "$repo"
python3 -B physical/pin_windows.py "$finish" "$out/windows"
python3 -B -m physical.oe_loads "$finish" "$out/windows/windows.json" "$out/loads"
