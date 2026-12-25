#!/usr/bin/env bash
# Use only on a fresh output of make oe-bundle.
set -eo pipefail
base=$(cd "$1" && pwd -P)
cd "$HOME"
source tools/squashfs-root/entrypoint >/dev/null
export PATH="$PATH:$HOME/env/bin" PDK_ROOT="$HOME/pdk" PDK=ihp-sg13cmos5l
export CI=true OMP_NUM_THREADS=3 OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
test "$(git -C "$HOME/support" rev-parse HEAD)" = 12165dff23cd60063b3680e42f4ac758f5503a9c
cd "$base"
echo '9bc2b53336a12e7bcf64d2504ac7a69b7bcd69c79b7d487a2a63b2d38a49c929  source.sha256' | sha256sum -c -
sha256sum --quiet -c source.sha256
test "$(find . -type l | wc -l)" = 0
test "$(find . -type f | wc -l)" -eq "$(($(wc -l < source.sha256)+1))"
for item in runs tt .git src/config_merged.json src/user_config.json; do test ! -e "$item"; done
ln -s "$HOME/support" tt
"$HOME/env/bin/python" tt/tt_tool.py --pdk "$PDK" --create-user-config
mkdir -p runs/wokwi
python -m librelane --pdk-root "$PDK_ROOT" --pdk "$PDK" --run-tag wokwi \
    --force-run-dir runs/wokwi --to OpenROAD.ResizerTimingPostGRT --hide-progress-bar src/config_merged.json
sha256sum --quiet -c source.sha256
echo 'f9b2b8975e1b954e59e9929d27a8c43a508068ddb6ec86857b7f6f99767d8d94  runs/wokwi/45-openroad-resizertimingpostgrt/tt_um_lanes.odb' | sha256sum -c -
