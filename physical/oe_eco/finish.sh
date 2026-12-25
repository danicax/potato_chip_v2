#!/usr/bin/env bash
# Begin in a validated repair directory. Resume only downstream steps.
set -eo pipefail
repair=$(pwd -P)
origin=$(cd "$1" && pwd -P)
cd "$HOME"
source tools/squashfs-root/entrypoint >/dev/null
export PATH="$PATH:$HOME/env/bin" PDK_ROOT="$HOME/pdk" PDK=ihp-sg13cmos5l
export CI=true OMP_NUM_THREADS=3 OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
cd "$origin"
echo '9bc2b53336a12e7bcf64d2504ac7a69b7bcd69c79b7d487a2a63b2d38a49c929  source.sha256' | sha256sum -c -
sha256sum --quiet -c source.sha256
test "$(git -C tt rev-parse HEAD)" = 12165dff23cd60063b3680e42f4ac758f5503a9c
echo 'f9b2b8975e1b954e59e9929d27a8c43a508068ddb6ec86857b7f6f99767d8d94  runs/wokwi/45-openroad-resizertimingpostgrt/tt_um_lanes.odb' | sha256sum -c -
cd "$repair"
sha256sum --quiet -c results.sha256
test -f rerouted.drc && test ! -s rerouted.drc
grep -q 'Found 0 net violations.' edit.log
grep -q 'Found 0 pin violations.' edit.log
test "$(grep -c 'All shapes on net .* are connected.' edit.log)" -eq 2
mkdir finish
base="$repair/finish"
cd "$base"
cp -r "$origin"/{src,docs,LICENSE,info.yaml,source.sha256,librelane_plugin_sram_pdn.py,odb_stripes.py,variant.json,verify_route.py,harden.sh} .
ln -s "$HOME/support" tt
sha256sum --quiet -c source.sha256
mkdir -p runs/wokwi input
cd input
cp "$repair"/{rerouted.odb,rerouted.def,tt_um_lanes.nl.v,tt_um_lanes.pnl.v,edit.log} .
cp "$origin"/runs/wokwi/45-*/tt_um_lanes.sdc route.sdc
cat > verify.tcl <<'TCL'
read_db rerouted.odb
check_placement -verbose
if {![design_is_routed -verbose]} {error "unrouted"}
write_verilog verify.v
write_verilog -include_pwr_gnd verify.pnl.v
exit
TCL
openroad -no_init -no_splash -exit verify.tcl > verify.log 2>&1
cmp verify.v tt_um_lanes.nl.v
cmp verify.pnl.v tt_um_lanes.pnl.v
python3 - "$origin" <<'PY'
import json,re,sys
from pathlib import Path
source=Path(sys.argv[1])
orig,=(source/"runs/wokwi").glob("45-*/state_out.json")
state=json.loads(orig.read_text())
cfg=json.loads(Path("../src/config_merged.json").read_text())
assert cfg["DESIGN_NAME"]=="tt_um_lanes" and cfg["CLOCK_PERIOD"]==16.666
assert cfg["SIGNOFF_SDC_FILE"]=="dir::signoff.sdc" and cfg["RT_MAX_LAYER"]=="Metal4"
assert cfg["DIE_AREA"]=="0 0 1724.16 710.64" and cfg["PL_TARGET_DENSITY_PCT"]==40
assert Path(state["sdc"]).read_bytes()==Path("route.sdc").read_bytes()
assert re.findall(r"Number of violations = (\d+)\.",Path("edit.log").read_text())[-1]=="0"
files=dict(odb="rerouted.odb",nl="tt_um_lanes.nl.v",pnl="tt_um_lanes.pnl.v",sdc="route.sdc",**{"def":"rerouted.def"})
fresh={k:str(Path(v).resolve(strict=True)) for k,v in files.items()}
for key in ("json_h","vh"):
    fresh[key]=str(Path(state[key]).resolve(strict=True))
# Keep the unchanged RTL lint, synthesis and floorplan facts only.
# Timing, extraction, antenna, LVS and electrical counts must be recomputed.
fresh["metrics"]={k:state["metrics"][k] for k in (
    "design__lint_error__count", "synthesis__check_error__count", "design__instance_unmapped__count",
    "design__instance__count__class:macro","design__die__bbox")}
fresh["metrics"]["route__drc_errors"]=int(re.findall(r"Number of violations = (\d+)\.",Path("edit.log").read_text())[-1])
Path("state.json").write_text(json.dumps(fresh,indent=2)+"\n")
PY
sha256sum rerouted.* tt_um_lanes.* route.sdc state.json edit.log > files.sha256
cd ..
python -m librelane --pdk-root "$PDK_ROOT" --pdk "$PDK" --run-tag wokwi \
    --force-run-dir runs/wokwi --from Odb.RemoveRoutingObstructions \
    --with-initial-state "$base/input/state.json" --hide-progress-bar src/config_merged.json
(cd input && sha256sum --quiet -c files.sha256)
sha256sum --quiet -c source.sha256
# Use the same final power-grid, independent KLayout and route audit as the base.
sed -n '/^f="\$base\/runs\/wokwi\/final"/,$p' harden.sh > final-check.sh
test -s final-check.sh
source final-check.sh
