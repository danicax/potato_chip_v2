# Detour the remaining cross-macro guides before electrical optimization.
set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um
set src $::env(ROUTE)
set pdk $::env(V2_PDK)
set lib $pdk/libs.ref
define_corners nom_slow_1p08V_125C
foreach path {
    sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_slow_1p08V_125C.lib
    sg13cmos5l_io/lib/sg13cmos5l_io_slow_1p08V_3p0V_125C.lib
    sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_slow_1p08V_125C.lib
} { read_liberty -corner nom_slow_1p08V_125C $lib/$path }
read_db $::env(GUIDED)/short.odb
read_sdc $src/src/signoff.sdc
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
# Run in a fresh OpenROAD session so the prior set_nets_to_route
# selection cannot restrict the diode repairs.
set pass 0
while {[check_antennas -report_file antennas$pass.rpt]} {
    if {$pass >= 3} {error "antenna repair failed"}
    repair_antennas sg13cmos5l_antennanp -ratio_margin 10 -allow_congestion
    incr pass
    detailed_route -or_seed 42 -droute_end_iter 16 -drc_report_iter_step 2 -verbose 1 -output_drc pass$pass.drc
    write_db pass$pass.odb
    if {![design_is_routed -verbose] || [detailed_route_num_drvs]!=0} {error "incomplete antenna repair"}
}
write_db clean.odb
check_placement -verbose
write_def clean.def
write_verilog tt_um_lanes.nl.v
write_verilog -include_pwr_gnd tt_um_lanes.pnl.v
check_power_grid -net VPWR
check_power_grid -net VGND
define_process_corner -ext_model_index 0 CURRENT_CORNER
extract_parasitics -ext_model_file $pdk/libs.tech/librelane/IHP_rcx_patterns.rules -lef_res
write_spef tt_um_lanes.nom.spef
exit
