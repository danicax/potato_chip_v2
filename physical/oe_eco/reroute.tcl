# Rebuild guides from the post-resize registered G3 database.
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
read_db $src/runs/wokwi/45-openroad-resizertimingpostgrt/tt_um_lanes.odb
read_sdc $src/src/signoff.sdc
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
# Leave track capacity for vias and pin access, not just long wires.
set_global_routing_layer_adjustment Metal2 0.15
set_global_routing_layer_adjustment Metal3 0.09
set_global_routing_layer_adjustment Metal4 0.01
set_global_routing_region_adjustment {1490 170 1620 435} -layer Metal2 -adjustment 0.15
global_route -congestion_iterations 60 -verbose -allow_congestion
write_guides alternate.guide
write_db guided.odb
detailed_route -droute_end_iter 28 -or_seed 42 -verbose 1 -drc_report_iter_step 4 -output_drc alternate.drc
write_db alternate.odb
write_def alternate.def
write_verilog tt_um_lanes.nl.v
write_verilog -include_pwr_gnd tt_um_lanes.pnl.v
check_antennas -report_file antennas.rpt
define_process_corner -ext_model_index 0 CURRENT_CORNER
extract_parasitics -ext_model_file $pdk/libs.tech/librelane/IHP_rcx_patterns.rules -lef_res
write_spef tt_um_lanes.nom.spef
exit
