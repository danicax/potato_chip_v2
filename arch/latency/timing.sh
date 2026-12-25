#!/usr/bin/env bash
# In an IHP VM temporary directory, alongside timing.tcl and ENGINE/mapped.v.
set -eo pipefail
here="$PWD"
cd "$HOME"
source tools/squashfs-root/entrypoint >/dev/null
cd "$here"
pdk="$HOME/pdk/ciel/ihp-sg13/versions/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.ref"
for ENGINE in "$@"; do
  export ENGINE
  for corner in slow_1p08V_125C typ_1p20V_25C fast_1p32V_m40C; do
    export CELL_LIB="$pdk/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_$corner.lib"
    export SRAM_LIB="$pdk/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_${corner/m40C/m55C}.lib"
    echo "@@ $ENGINE $corner"
    sha256sum "$ENGINE/mapped.v" "$CELL_LIB" "$SRAM_LIB" timing.tcl
    sta -no_splash -exit timing.tcl
  done
done
