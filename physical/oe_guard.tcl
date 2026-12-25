# Apply only to the registered G3 placement. The independent SAT check
# must prove each guard's Y equals its B_N for all initial states.
set srcpin [[$b findInst _34091_] findITerm Y]
set root [$srcpin getNet]
if {[$root getName] ne "_10232_" || [llength [$root getITerms]] != 6} {
    error "review reset fanout before adding a tap"
}
# Add a single load at the clear source. A separate buffer drives both
# gates, leaving the existing reset tree in place.
lappend touched [$root getName]
odb::dbWire_destroy [$root getWire]
set tap [branch eco_reset]
link eco_reset buf_4 473760 563220 $root $tap
foreach {pin reg input} {0 _65273_ _01281_ 4 _65277_ _01399_} {
    set flop [$b findInst $reg]
    set d [$flop findITerm D]
    if {[[$d getNet] getName] ne $input} {error "unexpected enable D pin"}
    set data [disconnect $d]
    set new [branch eco_guard$pin]
    set guard [odb::dbInst_create $b [$db findMaster sg13cmos5l_nor2b_1] eco_guard$pin]
    foreach {port supply} {VDD VPWR VSS VGND} {
        [$guard findITerm $port] connect [$b findNet $supply]
    }
    [$guard findITerm A] connect $tap
    [$guard findITerm B_N] connect $data
    [$guard findITerm Y] connect $new
    $d connect $new
    lassign [$flop getLocation] x y
    $guard setLocation [expr {$x - 4320}] $y
    $guard setPlacementStatus PLACED
}
