// The next host and peer inputs arrive at the falling edge. Sample the
// response just before the rising edge, like tests/pins.cpp. Also keep every
// output transition between edges, including transient enable and data faults.
`timescale 1ps/1ps
module timed_gate;
    reg clk = 0;
    reg [23:0] pins;
    wire [7:0] value, oe, host;
    tt_um_lanes dut(.clk(clk), .ena(pins[17]), .rst_n(pins[16]),
                    .ui_in(pins[7:0]), .uio_in(pins[15:8]),
                    .uo_out(host), .uio_out(value), .uio_oe(oe));
    integer input_fd, trace_fd, event_fd, r, n = -1;
    time epoch;
    always @(value or oe)
        if (n >= 0) $fwrite(event_fd, "%0d %0d %b %b\n", n, $time-epoch, value, oe);
    initial begin
        input_fd = $fopen("input", "r");
        trace_fd = $fopen("out", "w");
        event_fd = $fopen("events", "w");
        if (!input_fd || !trace_fd || !event_fd) $fatal(1, "missing trace files");
        while (!$feof(input_fd)) begin
            r = $fscanf(input_fd, "%h\n", pins);
            if (r != 1) $fatal(1, "bad stimulus");
            #10416;
            $fwrite(trace_fd, "%b %b %b\n", value & oe, oe, host);
            epoch = $time;
            n = n + 1;
            clk = 1; #10417; clk = 0;
        end
        #10416;
        $finish;
    end
endmodule
