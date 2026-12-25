# Isolated trial on the exact pre-filler V2 routing database in run.sh.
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
read_db $src/runs/wokwi/47-openroad-detailedrouting/tt_um_lanes.odb
read_sdc $src/src/signoff.sdc
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
set b [ord::get_db_block]
set db [ord::get_db]
set frozen {}
set touched {}
foreach i [$b getInsts] {
    if {[$i getPlacementStatus] eq "PLACED"} {
        lappend frozen $i
        $i setPlacementStatus FIRM
    }
}
proc link {tag master x y net_in net_out} {
    global db b
    set inst [odb::dbInst_create $b [$db findMaster sg13cmos5l_$master] $tag]
    foreach {pin power} {VDD VPWR VSS VGND} {[$inst findITerm $pin] connect [$b findNet $power]}
    [$inst findITerm A] connect $net_in
    [$inst findITerm X] connect $net_out
    $inst setLocation $x $y
    $inst setPlacementStatus PLACED
}
proc disconnect {term} {
    global touched
    set net [$term getNet]
    if {[$net getWire] eq "NULL" || [$net getName] in $touched} {error "unexpected or reused net"}
    lappend touched [$net getName]
    odb::dbWire_destroy [$net getWire]
    $term disconnect
    return $net
}
proc branch {tag} {
    global b touched
    lappend touched ${tag}_net
    return [odb::dbNet_create $b ${tag}_net]
}
# Drive the two long read nets near the SRAM pins. Isolate the slow
# write masks and the other two long wires from their original drivers.
foreach {driver pin tag strength x y} {
    sram1 {A_DOUT[31]} read31 8 1061760 245700
    sram0 {A_DOUT[6]} read6 4 283680 245700
    _41913_ Y mask1 4 834720 257460
    _48794_ Y mask2 4 1292160 257460
    wire18205 X long0 8 1083840 139860
    wire19361 X long1 8 1083360 238140
} {
    set term [[$b findInst $driver] findITerm $pin]
    set orig [disconnect $term]
    set segment [branch eco_$tag]
    $term connect $segment
    link eco_$tag buf_$strength $x $y $segment $orig
}
# Keep the antenna cells on the same branch as their protected loads.
set src_term [[$b findInst wire18964] findITerm X]
set orig [$src_term getNet]
if {[llength [$orig getITerms]]!=9} {error "unexpected fanout"}
set segment [branch eco_fanout]
set first 1
foreach {inst pin} {ANTENNA_29 A ANTENNA_31 A ANTENNA_32 A _54746_ A1 place7222 A} {
    set term [[$b findInst $inst] findITerm $pin]
    if {[$term getNet] ne $orig} {error "wrong antenna branch"}
    if {$first} {disconnect $term; set first 0} else {$term disconnect}
    $term connect $segment
}
link eco_fanout buf_4 846240 506940 $orig $segment
# Increase margin at the only two hold endpoints below 30 ps.
foreach n {64258 64259} {
    set inst [$b findInst _${n}_]
    set term [$inst findITerm D]
    set orig [disconnect $term]
    set segment [branch eco_hold$n]
    $term connect $segment
    lassign [$inst getLocation] x y
    link eco_hold$n dlygate4sd3_1 $x $y $orig $segment
}
# Delay both enable transitions. The RTL retains the data across release.
foreach pin {0 1 2 3 4 5 6} depth {4 5 4 5 5 5 6} {
    set port [$b findBTerm [format {uio_oe[%d]} $pin]]
    set terms [[$port getNet] getITerms]
    if {[llength $terms]!=1} {error "unexpected OE load"}
    set driver [[lindex $terms 0] getInst]
    if {![regexp {^sg13cmos5l_buf_[12]$} [[$driver getMaster] getName]]} {error "wrong OE buffer"}
    lassign [$driver getLocation] x y
    set term [$driver findITerm A]
    set a [disconnect $term]
    for {set j 0} {$j<$depth} {incr j} {
        set tag eco_oe${pin}_$j
        set z [branch $tag]
        link $tag dlygate4sd3_1 [expr {$x+($depth-$j)*8640}] $y $a $z
        set a $z
    }
    $term connect $a
}
detailed_placement -incremental -max_displacement {85 85}
foreach i $frozen {$i setPlacementStatus PLACED}
check_placement -verbose
set_nets_to_route $touched
global_route -allow_congestion -congestion_iterations 10
detailed_route -droute_end_iter 16 -or_seed 42 -verbose 1 -output_drc rerouted.drc
if {![design_is_routed -verbose] || [detailed_route_num_drvs]!=0} {error "incomplete repair"}
write_db rerouted.odb
write_def rerouted.def
write_verilog tt_um_lanes.nl.v
write_verilog -include_pwr_gnd tt_um_lanes.pnl.v
check_antennas -report_file antennas.rpt
check_power_grid -net VPWR
check_power_grid -net VGND
define_process_corner -ext_model_index 0 CURRENT_CORNER
extract_parasitics -ext_model_file $pdk/libs.tech/librelane/IHP_rcx_patterns.rules -lef_res
write_spef tt_um_lanes.nom.spef
exit
