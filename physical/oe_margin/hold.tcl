# Independent pre-fill experiments on the power-corrected registered G3.
set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um
set lib $::env(V2_PDK)/libs.ref
define_corners nom_slow_1p08V_125C
foreach path {
    sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_slow_1p08V_125C.lib
    sg13cmos5l_io/lib/sg13cmos5l_io_slow_1p08V_3p0V_125C.lib
    sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_slow_1p08V_125C.lib
} { read_liberty -corner nom_slow_1p08V_125C $lib/$path }
read_db $::env(POWERED)/rerouted.odb
read_sdc $::env(ROUTE)/src/signoff.sdc
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
set b [ord::get_db_block]
set db [ord::get_db]
set master [$db findMaster sg13cmos5l_dlygate4sd3_1]
set frozen {}
foreach i [$b getInsts] {
    if {[$i getPlacementStatus] eq "PLACED"} {
        lappend frozen $i
        $i setPlacementStatus FIRM
    }
}
# Worst fast-corner D inputs from the exact, audited placement.
set targets {64571 64529 64638 65227}
if {$::env(THRESHOLD) eq "60"} {
    lappend targets 65076 65075 64560 64559 65074 65088 65089 63729 64791 65260 64063 64014 64628 63999 64053 65062 64785 64030
} elseif {$::env(THRESHOLD) ne "50"} {error "select 50 or 60 ps"}
set touched {}
foreach n $targets {
    set dest [$b findInst _${n}_]
    set d [$dest findITerm D]
    set feed [$d getNet]
    if {[$feed getWire] eq "NULL" || [$feed getName] in $touched} {error "missing or shared input"}
    set name eco_margin$n
    set inst [odb::dbInst_create $b $master $name]
    set branch [odb::dbNet_create $b [format "%s_net" $name]]
    lappend touched [$feed getName] [$branch getName]
    odb::dbWire_destroy [$feed getWire]
    $d disconnect
    $d connect $branch
    [$inst findITerm A] connect $feed
    [$inst findITerm X] connect $branch
    foreach {pin rail} {VDD VPWR VSS VGND} {[$inst findITerm $pin] connect [$b findNet $rail]}
    lassign [$dest getLocation] x y
    $inst setLocation $x $y
    $inst setPlacementStatus PLACED
}
puts "Hold targets $targets"
detailed_placement -incremental -max_displacement {85 85}
foreach i $frozen {$i setPlacementStatus PLACED}
check_placement -verbose
set_nets_to_route $touched
global_route -allow_congestion -congestion_iterations 10
detailed_route -droute_end_iter 16 -drc_report_iter_step 2 -or_seed 42 -verbose 1 -output_drc rerouted.drc
if {![design_is_routed -verbose] || [detailed_route_num_drvs]!=0} {error "incomplete repair"}
write_db rerouted.odb
write_def rerouted.def
write_verilog tt_um_lanes.nl.v
write_verilog -include_pwr_gnd tt_um_lanes.pnl.v
check_antennas -report_file antennas.rpt
check_power_grid -net VPWR
check_power_grid -net VGND
define_process_corner -ext_model_index 0 CURRENT_CORNER
extract_parasitics -ext_model_file $::env(V2_PDK)/libs.tech/librelane/IHP_rcx_patterns.rules -lef_res
write_spef tt_um_lanes.nom.spef
exit
