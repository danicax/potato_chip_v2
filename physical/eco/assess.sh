#!/usr/bin/env bash
# Intermediate electrical and OE trial on the new wires, before filler and LVS.
set -eo pipefail
here=$(pwd -P)
parent=$(cd "$1" && pwd -P)
checker=$(cd "$(dirname "$2")" && pwd -P)/$(basename "$2")
cd "$HOME"
source tools/squashfs-root/entrypoint >/dev/null
export V2_PDK="$HOME/pdk/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l"
cd "$here"
sha256sum --quiet -c results.sha256
mkdir trial
cd trial
cp "$parent/variant.json" .
ln -s "$parent/src" src
mkdir -p runs/wokwi/final/{nl,spef/nom}
ln -s "$here/tt_um_lanes.nl.v" runs/wokwi/final/nl/
ln -s "$here/tt_um_lanes.nom.spef" runs/wokwi/final/spef/nom/
python3 -B "$checker" . windows --launches
export NETLIST="$here/tt_um_lanes.nl.v" SPEF="$here/tt_um_lanes.nom.spef" SDC="$parent/src/signoff.sdc"
lib=$V2_PDK/libs.ref
for pair in slow_1p08V_125C:slow_1p08V_3p0V_125C typ_1p20V_25C:typ_1p2V_3p3V_25C fast_1p32V_m40C:fast_1p32V_3p6V_m40C
do
    c=${pair%:*}
    export CELL_LIB="$lib/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_$c.lib"
    export IO_LIB="$lib/sg13cmos5l_io/lib/sg13cmos5l_io_${pair#*:}.lib"
    export SRAM_LIB="$lib/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_${c/m40C/m55C}.lib"
    sed '/^puts {@@DOMAIN/,$d' "windows/$c.tcl" > "$c.tcl"
    cat >> "$c.tcl" <<'TCL'
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
report_check_types -max_slew -max_capacitance -max_fanout -violators -digits 6
report_checks -path_delay max -digits 6
report_checks -path_delay min -digits 6
exit
TCL
    sta -no_splash -exit "$c.tcl" > "$c.log" 2>&1
    echo "$c"
    grep -E 'worst slack|VIOLATED|Startpoint:|Endpoint:' "$c.log" |head -22
    if grep -Eq '^(Error:|Warning:)' "$c.log"; then exit 1; fi
done
