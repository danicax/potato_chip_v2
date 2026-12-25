`timescale 1ps/1ps
`default_nettype none
// The chip on a board that is run by a program on the other end of a pipe (fake_board.py). One command on each line:
//   0 T 0    let T ps pass
//   1 I V    set input I to V: 0 to 7 is ui, 8 to 14 is what the world outside puts on the protocol pins, 15 is uio[7], 16 is rst_n, 17 is ena
//   2 0 0    print uo, uio_out and uio_oe
//   3 H L    a clock that is H ps high and L ps low, none if H is 0
//   4 0 0    the end
//   5 T 0    one rising edge of the clock, now, and the clock falls T ps later. For a test that makes every edge itself, after 3 0 0. What
//            the lines before it changed at this instant is there before the edge, and what the lines after it change comes after the
//            edge. With the clock of 3 H L a change at the instant of an edge always comes after it
module live_tb;
    reg clk = 0;
    reg [17:0] in = 18'bx;
    wire [7:0] uo, uio_out, uio_oe;
    // a protocol pin that the chip drives has the chip's level
    wire [7:0] uio = {in[15], uio_oe[6:0] & uio_out[6:0] | ~uio_oe[6:0] & in[14:8]};
    tt_um_lanes chip(.ui_in(in[7:0]), .uo_out(uo), .uio_in(uio), .uio_out(uio_out), .uio_oe(uio_oe), .ena(in[17]), .clk(clk), .rst_n(in[16]));
    integer what, a, b, high = 0, low = 0;
    initial while ($fscanf(32'h8000_0000, "%d %d %d", what, a, b) == 3) case (what)
        0: #(a);
        1: in[a] = b[0];
        2: begin $display("%b %b %b", uo, uio_out, uio_oe); $fflush; end
        3: begin high = a; low = b; end
        5: begin #0 clk = 1; clk <= #(a) 1'b0; #0; end
        default: $finish;
    endcase
    always if (high > 0) begin #(high) clk = 0; #(low) clk = 1; end
           else begin clk = 0; wait (high > 0); end
endmodule
`default_nettype wire
