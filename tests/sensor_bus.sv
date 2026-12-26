`timescale 1ns/1ps
// The controller only pulls low or lets go. Resolve the live DUT feedback
// on SDA, including while the master owns the line. No reply bits are inputs.
module sensor_bus;
    reg clk = 0;
    reg [16:0] command;
    wire [7:0] data, enable, host;
    wire [7:0] pads = command[15:8] & ~(enable & ~data);
    tt_um_lanes dut(.clk(clk), .rst_n(command[16]), .ena(1'b1), .ui_in(command[7:0]),
        .uio_in(pads), .uo_out(host), .uio_out(data), .uio_oe(enable));
    integer src, sink, n = 0;
    initial begin
        src = $fopen("controller.hex", "r");
        sink = $fopen("samples", "w");
        if (!src || !sink) $fatal(1, "sensor files");
        while (!$feof(src)) begin
            if ($fscanf(src, "%h\n", command) != 1) $fatal(1, "invalid command");
            #5;
            if (n > 0 && ((enable !== 0 && enable !== 2) || (enable & data) !== 0))
                $fatal(1, "unexpected pin owner, X or high drive at %0d", n);
            if (n > 0 && !command[15] && command[7:4] == 7)
                $fwrite(sink, "%b %b %b\n", enable[1], pads[1], host);
            else
                $fwrite(sink, "%b %b -\n", enable[1], pads[1]);
            clk = 1; #10; clk = 0; #5;
            n = n + 1;
        end
        $fclose(sink);
        $finish;
    end
endmodule
