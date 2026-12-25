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
read_db $::env(GUIDED)/alternate.odb
read_sdc $src/src/signoff.sdc
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
set b [ord::get_db_block]
set crossings {net18810 net18244 clknet_7_17_0_clk_regs clknet_7_18_0_clk_regs}
foreach n $crossings {
    set net [$b findNet $n]
    if {$net eq "NULL" || [$net getWire] eq "NULL"} {error "missing $n"}
    odb::dbWire_destroy [$net getWire]
}
set_nets_to_route $crossings
global_route -congestion_iterations 50 -verbose
write_guides crossings.guide
write_db crossings.odb
proc detail {iter} {
    detailed_route -or_seed 42 -droute_end_iter 12 -drc_report_iter_step 2 -verbose 1 -output_drc pass$iter.drc
    write_db pass$iter.odb
    if {![design_is_routed -verbose] || [detailed_route_num_drvs]!=0} {error "incomplete detour"}
}
detail 0
check_antennas -report_file antennas0.rpt
exit
