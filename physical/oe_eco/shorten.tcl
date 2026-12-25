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
read_db $::env(GUIDED)/pass0.odb
read_sdc $src/src/signoff.sdc
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
set b [ord::get_db_block]
# Shorten large wire detours on either side of SRAM 1, including two
# late clock branches which feed the failing hold endpoints.
set crossings {
    net17769 net20057 net17691 net18724 net18697 net18828 net17640 net18455 net17584
    clknet_7_64_0_clk_regs clknet_7_65_0_clk_regs clknet_7_25_0_clk_regs
}
foreach n $crossings {
    set net [$b findNet $n]
    if {$net eq "NULL" || [$net getWire] eq "NULL"} {error "missing $n"}
    odb::dbWire_destroy [$net getWire]
}
set_nets_to_route $crossings
global_route -congestion_iterations 50 -verbose
write_guides shorten.guide
write_db shorten.odb

detailed_route -or_seed 42 -droute_end_iter 16 -drc_report_iter_step 2 -verbose 1 -output_drc short.drc
write_db short.odb
if {![design_is_routed -verbose] || [detailed_route_num_drvs]!=0} {error "failed short route"}
check_antennas -report_file antennas.rpt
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
