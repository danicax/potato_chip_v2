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
export WIRED=$(cd "$2" && pwd -P)
cd "$WIRED"
sha256sum --quiet -c results.sha256
echo '2d1ceb0d6b095d5a998676adc96b3c237690f37820d60b60e4a7808e2e937110  rerouted.odb' | sha256sum -c -
test -f rerouted.drc && test ! -s rerouted.drc
cd "$here"
test ! -e power.log
openroad -no_init -no_splash -exit -threads 3 power.tcl >power.log 2>&1 || { tail -15 power.log; exit 1; }
grep -q 'Verified 44 diode loads and 88 supply terminals. Connected 50.' power.log
grep -q 'Found 0 net violations.' power.log
grep -q 'Found 0 pin violations.' power.log
test "$(grep -c 'All shapes on net .* are connected.' power.log)" -eq 2
# No signal layout changes. Use the actual detailed-route report for those wires.
cmp "$WIRED/tt_um_lanes.nl.v" tt_um_lanes.nl.v
python3 - "$WIRED" <<'PY'
import re, sys
from pathlib import Path
old = Path(sys.argv[1])
# Compare every power-aware instance, allowing just these 50 insertions.
pnl = "tt_um_lanes.pnl.v"
expected = (old/pnl).read_text()
for i in range(20, 45):
    head = f"sg13cmos5l_antennanp ANTENNA_{i} ("
    if expected.count(head + ".A(") != 1:
        raise SystemExit(f"unexpected diode {i}")
    expected = expected.replace(head, head + ".VDD(VPWR),\n    .VSS(VGND),\n    ")
if expected != Path(pnl).read_text():
    raise SystemExit("power-aware netlist delta beyond antenna supplies")

def geometry(path):
    # OpenROAD can compress SPECIALNETS pin lists to wildcard notation.
    # Suppress only the two rails' terminal lists, retaining all metal and vias.
    text = path.read_text()
    for rail, use in (("VGND", "GROUND"), ("VPWR", "POWER")):
        text, count = re.subn(r"(?m)^    - " + rail + r" (?:\(\s*\S+\s+\S+\s*\)\s+)+\+ USE " + use,
                              "    - " + rail + " + USE " + use, text)
        if count != 2:
            raise SystemExit(f"missing {rail} records")
    return text

if geometry(old/"rerouted.def") != geometry(Path("rerouted.def")):
    raise SystemExit("DEF geometry or signal routes changed")
PY
cp "$WIRED"/{edit.log,rerouted.drc} .
sha256sum power.sh power.tcl power.log rerouted.* tt_um_lanes.* edit.log > results.sha256
cat results.sha256
