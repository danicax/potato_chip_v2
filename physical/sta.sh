#!/usr/bin/env bash
# Run in a copied timing package or in this directory with a local IHP PDK.
set -eo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
if ! command -v sta > /dev/null; then
    cd "$HOME"
    source tools/squashfs-root/entrypoint > /dev/null
fi
cd "$here"
export V2_PDK="${V2_PDK:-$HOME/pdk/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l}"
python3 -B timing.py "$@"
