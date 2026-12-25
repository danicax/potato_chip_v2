`default_nettype none
// Plays a list of host bytes ({uio7, ui}) and prints the pins every time they change, and every byte the host reads. Everything here is at the real pins.
module loader_tb;
    reg clk = 0, rst_n = 0, data = 0;
    reg [7:0] ui = 0;
    wire [7:0] uo, uio_out, uio_oe;
    tt_um_lanes chip(.ui_in(ui), .uo_out(uo), .uio_in({data, 7'h7f}), .uio_out(uio_out), .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
    reg [8:0] host [0:65535];
    reg [8*200:1] file;
    reg [13:0] last_pins = 0;
    integer n, i;
    initial begin
        if (!$value$plusargs("n=%d", n) || !$value$plusargs("file=%s", file)) $fatal;
        $readmemh(file, host, 0, n-1);
        repeat (3) begin #5 clk = 1; #5 clk = 0; end
        rst_n = 1;
        for (i = 0; i < n; i = i + 1) begin
            {data, ui} = host[i];
            #1 if (host[i] == 9'h060 || host[i][8:3] == 6'b001110) $display("B %0d %h", i, uo);
            #4 clk = 1; #5 clk = 0;
            if ({uio_oe[6:0], uio_out[6:0]} !== last_pins) $display("P %0d %b %b", i, uio_oe[6:0], uio_out[6:0] & uio_oe[6:0]);
            last_pins = {uio_oe[6:0], uio_out[6:0]};
        end
        $finish;
    end
endmodule
`default_nettype wire
