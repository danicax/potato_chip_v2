#!/usr/bin/env bash
# Run inside a fresh V2 package on the prepared IHP Linux guest.
set -eo pipefail
base="$(cd "$(dirname "$0")" && pwd)"
cd "$HOME"
source tools/squashfs-root/entrypoint
export PATH="$PATH:$HOME/env/bin" PDK_ROOT="$HOME/pdk" PDK=ihp-sg13cmos5l
export CI=true OMP_NUM_THREADS=3 OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
test "$(git -C "$HOME/support" rev-parse HEAD)" = 12165dff23cd60063b3680e42f4ac758f5503a9c
test "$(df -Pk "$base" | awk 'NR==2 {print $4}')" -gt 3000000
cd "$base"
for item in runs tt .git src/config_merged.json src/user_config.json; do
    test ! -e "$item" && test ! -L "$item" || { echo "Use a fresh source bundle. Found $item"; exit 2; }
done
sha256sum --quiet -c source.sha256
test "$(find . -type l | wc -l)" = 0
test "$(find . -type f | wc -l)" -eq "$(($(wc -l < source.sha256)+1))"
git init -q
git add -f -- source.sha256
while read -r key path; do git add -f -- "$path"; done < source.sha256
git -c user.name="Local physical review" -c user.email="local@invalid" commit -qm "V2 route experiment"
ln -s "$HOME/support" tt
"$HOME/env/bin/python" tt/tt_tool.py --pdk "$PDK" --create-user-config
sha256sum --quiet -c source.sha256
date -u
"$HOME/env/bin/python" tt/tt_tool.py --pdk "$PDK" --harden --no-docker
sha256sum --quiet -c source.sha256
f="$base/runs/wokwi/final"
top=tt_um_lanes
out="$base/check"
mkdir "$out"
cp -r tt/precheck "$out/"
ln -s "$base/tt/tech" "$out/tech"
for k in gds lef; do cp "$f/$k/$top.$k" "$out/$top.$k"; done
cp "$f/nl/$top.nl.v" "$out/$top.v"
cd "$out"
printf 'read_db ../runs/wokwi/final/odb/tt_um_lanes.odb\ncheck_power_grid -net VPWR\ncheck_power_grid -net VGND\nexit\n' > final-grid.tcl
openroad -no_init -no_splash -exit final-grid.tcl > final-grid.log 2>&1
test "$(grep -c 'All shapes on net .* are connected.' final-grid.log)" -eq 2
cd precheck
export QT_QPA_PLATFORM=offscreen PATH="$HOME/check/bin:$PATH"
python precheck.py --gds "$out/$top.gds" --tech "$PDK" > "$out/precheck.log" 2>&1
cp reports/results.xml "$out/precheck.xml"
cd "$base"
sha256sum --quiet -c source.sha256
python3 verify_route.py > check/route.json
cat check/route.json
date -u
