`timescale 1ps/1ps
`default_nettype none
// The chip on a desk: its clock runs on its own, and everything else happens whenever the file says, not on a clock edge.
//   TIME i LEVEL   input number i: 0 to 7 is ui, 8 to 15 is uio, 16 is rst_n, 17 is ena
//   TIME 20 N      sample uo, and print it as number N
//   TIME 30 0      the end
// Prints U for a sampled byte, P for every change of the pins with the clock the chip is in, and DIP if a pin changes its level on the clock on which it is let go.
module wild_tb;
    reg clk = 0;
    reg [17:0] in = 18'h0;
    wire [7:0] uo, uio_out, uio_oe;
    reg back = 0;                       // +back=1: the pins are connected to nothing, so the chip sees what it drives itself
    wire [7:0] uio = back ? {in[15], uio_oe[6:0] & uio_out[6:0] | ~uio_oe[6:0] & in[14:8]} : in[15:8];
    tt_um_lanes chip(.ui_in(in[7:0]), .uo_out(uo), .uio_in(uio), .uio_out(uio_out), .uio_oe(uio_oe), .ena(in[17]), .clk(clk), .rst_n(in[16]));
    reg [8*200:1] file;
    integer f, what, value, period, taps;
    time when_;
    reg [13:0] pins = 0;
    initial begin
        if (!$value$plusargs("file=%s", file) || !$value$plusargs("period=%d", period)) $fatal;
        if (!$value$plusargs("taps=%d", taps)) taps = 0;
        if ($value$plusargs("back=%d", value)) back = value[0];
        f = $fopen(file, "r");
        while ($fscanf(f, "%d %d %d", when_, what, value) == 3) begin
            if (when_ > $time) #(when_ - $time);
            if (what < 18) in[what] = value[0];
            else if (what == 20) $display("U %0d %h", value, uo);
            else $finish;
        end
        $finish;
    end
    initial forever begin #(period / 2) clk = 1; #(period - period / 2) clk = 0; end
    always @(negedge clk) begin
        if ((pins[13:7] & ~uio_oe[6:0] & (pins[6:0] ^ uio_out[6:0])) != 0) $display("DIP %0d %b %b", chip.clock, pins[6:0], uio_out[6:0]);
        if ({uio_oe[6:0], uio_out[6:0] & uio_oe[6:0]} !== {pins[13:7], pins[6:0] & pins[13:7]})
            $display("P %0d %b %b", chip.clock, uio_oe[6:0], uio_out[6:0] & uio_oe[6:0]);
        pins = {uio_oe[6:0], uio_out[6:0]};
        if (^uio_oe === 1'bx && in[16] && chip.clock > 4) $display("X");
    end
    // Everything that groups 1 and 2 ask for, so that two runs can be compared
    for (genvar g = 1; g < 3; g = g + 1) begin : tap
        always @(negedge clk) if (taps != 0 && chip.run)
            $display("G%0d %0d %h", g, chip.clock, {chip.pin_set[g], chip.pin_high[g], chip.pin_float[g], chip.share_put[g], chip.share_post[g], chip.share_index[g] & {3{chip.share_put[g] | chip.share_post[g]}},
                chip.groups[g].record, {54{chip.groups[g].record}} & {chip.groups[g].record_wide, chip.groups[g].record_kind, chip.groups[g].record_lane, chip.groups[g].record_high, chip.groups[g].record_low},
                chip.groups[g].fault, chip.groups[g].late, chip.groups[g].busy});
    end
endmodule
`default_nettype wire
