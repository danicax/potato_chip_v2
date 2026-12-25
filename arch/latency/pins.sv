`timescale 1ns/1ps
module bench;
    reg clk = 0, run, load, cs_n, sck, mosi;
    reg [1:0] turns;
    reg [5:0] slack;
    reg [7:0] address;
    reg [31:0] image;
    wire miso, oe, error, rx, take, emit_byte, hit, enabled, background, missed;
    wire [7:0] observed;
    hybrid dut (.*);
    integer i, n, fd;
    reg [52:0] stim [0:999999];
    initial begin
        if (!$value$plusargs("n=%d", n) || n <= 0 || n > 1000000) $fatal(1,"bad length");
        $readmemh("stim.hex", stim, 0, n-1);
        fd = $fopen("trace.txt","w");
        if (!fd) $fatal;
        for (i=0; i<n; i=i+1) begin
            {run,load,address,image,turns,slack,cs_n,sck,mosi} = stim[i];
            #4;
            // At the pin during cycle i, before the edge ending cycle i.
            if (run) $fwrite(fd,"%b %02h\n",{error,missed,enabled,background,hit,emit_byte,take,rx,oe,miso},
                             emit_byte ? observed : 8'd0);
            #1 clk = 1;
            #5 clk = 0;
        end
        $fclose(fd);
        $finish;
    end
endmodule
