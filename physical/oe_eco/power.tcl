# Attach only the 25 new antenna diodes to the existing supply rails.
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
read_db $::env(WIRED)/rerouted.odb
read_sdc $src/src/signoff.sdc
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
set block [ord::get_db_block]
set connected 0
for {set i 1} {$i <= 44} {incr i} {
    set inst [$block findInst ANTENNA_$i]
    if {$inst eq "NULL" || [[$inst getMaster] getName] ne "sg13cmos5l_antennanp"} {
        error "unexpected diode ANTENNA_$i"
    }
    if {[[$inst findITerm A] getNet] eq "NULL"} {error "floating input ANTENNA_$i"}
    foreach {pin rail} {VDD VPWR VSS VGND} {
        set term [$inst findITerm $pin]
        set net [$block findNet $rail]
        if {$net eq "NULL" || ![$net isSpecial]} {error "missing supply $rail"}
        if {$i >= 20} {
            if {[$term getNet] ne "NULL"} {error "unexpected connected terminal ANTENNA_$i/$pin"}
            $term connect $net
            incr connected
        }
        if {[$term getNet] ne $net} {error "wrong supply ANTENNA_$i/$pin"}
    }
}
if {$connected != 50} {error "missing diode power terminals"}
puts "Verified 44 diode loads and 88 supply terminals. Connected $connected."
check_placement -verbose
if {![design_is_routed -verbose]} {error "unrouted"}
check_antennas -report_file antennas.rpt
check_power_grid -net VPWR
check_power_grid -net VGND
write_db rerouted.odb
write_def rerouted.def
write_verilog tt_um_lanes.nl.v
write_verilog -include_pwr_gnd tt_um_lanes.pnl.v
exit
