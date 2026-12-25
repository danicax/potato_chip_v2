`timescale 1ns/1ps
module gatecheck;
    reg clk = 0;
    reg [23:0] in;
    wire [7:0] data, enable, host;
    tt_um_lanes dut(.clk(clk),.rst_n(in[16]),.ena(in[17]),.ui_in(in[7:0]),
        .uio_in(in[15:8]),.uo_out(host),.uio_out(data),.uio_oe(enable));
    integer source, sink, status;
    initial begin
        source = $fopen("input","r");
        sink = $fopen("out","w");
        if (source == 0 || sink == 0) $fatal(1, "cannot open gate trace");
        while (!$feof(source)) begin
            status = $fscanf(source,"%h\n",in);
            if (status != 1) $fatal(1, "invalid gate input");
            begin
                #5;
                $fwrite(sink,"%b %b %b\n",data & enable,enable,host);
                clk = 1; #10; clk = 0; #5;
            end
        end
        $finish;
    end
endmodule
