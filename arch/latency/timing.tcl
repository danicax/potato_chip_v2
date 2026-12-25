set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um
read_liberty $::env(CELL_LIB)
read_liberty $::env(SRAM_LIB)
read_verilog $::env(ENGINE)/mapped.v
link_design hybrid
create_clock -name clk -period 20.833 [get_ports clk]
set_clock_transition 0.15 [get_clocks clk]
set_clock_uncertainty 0.25 [get_clocks clk]
set_timing_derate -early 0.95
set_timing_derate -late 1.05
set ins [get_ports {run load address* image* turns* slack* cs_n sck mosi}]
set_input_delay 4.1666 -clock clk $ins
set_input_transition 0.15 $ins
set_output_delay 4.1666 -clock clk [all_outputs]
set_load 0.006 [all_outputs]
check_setup -verbose
report_worst_slack -max -digits 5
report_worst_slack -min -digits 5
report_tns -max -digits 5
report_tns -min -digits 5
report_check_types -max_capacitance -max_slew -violators -digits 5
puts "@@short"
report_checks -path_delay min -group_path_count 3000 -endpoint_path_count 1 -slack_max 0.0 -format end -digits 6
puts "@@setup"
report_checks -path_delay max -digits 5 -fields {slew capacitance fanout}
puts "@@hold"
report_checks -path_delay min -digits 5 -fields {slew capacitance fanout}
puts "@@pin"
report_checks -path_delay max -to [get_ports {miso oe}] -digits 5
exit
