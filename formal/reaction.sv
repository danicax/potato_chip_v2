`default_nettype none
// Formal inputs are the already-synchronized pin samples of the reaction unit.
// Only harness counters have defined power-on state. The DUT must reset itself.
module ownership(input wire clk, active, clear, take, tx,
                 input wire [6:0] pins, input wire [7:0] answer);
    (* anyconst *) reg [11:0] mapping;
    (* anyconst *) reg drain;
    // One-bit request and reply, no filter, all pin permutations.
    wire [127:0] cfg = {8'd12, 17'd0, 1'b1, 6'd0, 16'hff00, 16'hff00,
                       32'd0, 8'd3, 1'b0, drain, 10'd0, mapping};
    wire ok, driving, reply;
    wire [6:0] owned;
    wire [7:0] status;
    reaction dut(.clk(clk), .clear(clear), .active(active), .new_image(1'b0),
        .cfg(cfg), .cfg_ok(ok), .pins(pins), .owned(owned), .driving(driving),
        .reply(reply), .status(status), .take(take), .tx(tx), .answer(answer),
        .load(1'b0), .address(8'b0), .word(32'b0), .store(1'b0),
        .addr(8'b0), .store_high(1'b0), .value(8'b0));

    reg seen = 0, reset_q, deselected_q;
    always @(posedge clk) begin
        seen <= 1;
        reset_q <= !active || clear;
        deselected_q <= pins[mapping[8:6]];
    end
    always @* begin
        if (!active) assert(owned == 0 && !driving);
        if (seen && reset_q) assert(!driving && status[7:1] == 0);
        if (ok) begin
            if (active) begin
                assert(owned[mapping[11:9]]);
                assert((owned & (owned-1'b1)) == 0);
                assert(!owned[mapping[2:0]] && !owned[mapping[5:3]] && !owned[mapping[8:6]]);
            end
            if (drain && driving) assert(!reply);
            if (seen && deselected_q) assert(!driving);
        end
    end
endmodule

module echo(input wire clk);
    (* anyconst *) reg [7:0] data;
    (* anyconst *) reg [5:0] abort_at;
    (* anyconst *) reg little, falling, high_select;
    reg [5:0] t = 0;
    always @(posedge clk) t <= t+1'b1;
    // Reset at 0. Arm with select inactive at 1. Command on 2,4,..16.
    // First reply bit visible at 17. Peer captures on 18,20,..32.
    wire deselected = t < 2 || t >= 34 || t >= abort_at;
    wire sample = !deselected && !t[0];
    wire [2:0] in_bit = (t-2) >> 1;
    wire [2:0] out_bit = (t-18) >> 1;
    wire din = data[little ? in_bit : ~in_bit];
    wire [127:0] cfg = {8'd64,17'd0,1'b1,6'd0,16'hff00,16'hff00,32'd0,8'd0,
                        2'b00,high_select,little,falling,3'd7,4'd7,12'h688};
    wire [6:0] pins = {4'd0,deselected ^ high_select,sample ^ falling,din};
    wire ok, driving, reply, rx;
    wire [7:0] status;
    reaction dut(.clk(clk), .clear(t==0), .active(t!=0), .new_image(1'b0),
        .cfg(cfg), .cfg_ok(ok), .pins(pins), .driving(driving), .reply(reply),
        .status(status), .rx_valid(rx), .take(1'b0), .tx(1'b0), .answer(8'b0),
        .load(1'b0), .address(8'b0), .word(32'b0), .store(1'b0),
        .addr(8'b0), .store_high(1'b0), .value(8'b0));
    always @* if (t != 0) begin
        assert(ok && !rx && status[5:2] == 0);
        assert(driving == (t >= 17 && t <= 33 && t <= abort_at));
        if (t >= 18 && t <= 32 && !t[0] && t <= abort_at)
            assert(reply == data[little ? out_bit : ~out_bit]);
    end
endmodule

module cancel(input wire clk);
    (* anyconst *) reg [1:0] lag;
    (* anyconst *) reg abort_early;
    (* anyconst *) reg [7:0] old_data, fresh_data;
    reg [4:0] t = 0;
    always @(posedge clk) t <= t+1'b1;
    // Accept at 2, cancel by CS or budget on 3. The stale answer arrives
    // on 4..7, sometimes with a new chip select already active. Issue the
    // next request at 10 and verify its immediate *new* response.
    wire cs = t < 2 || (t == 3 && abort_early) || t == 4 || t >= 12;
    wire issue = t == 2 || t == 10;
    wire stale = t == 4 + lag;
    wire [6:0] pins = {4'b0, cs, issue, 1'b1};
    wire [127:0] cfg = {8'd16,88'd0,8'd1,24'h000688};
    wire [7:0] status;
    wire ok, driving, reply, rx;
    reaction dut(.clk(clk), .clear(t==0), .active(t!=0), .new_image(1'b0),
        .cfg(cfg), .cfg_ok(ok), .pins(pins), .driving(driving), .reply(reply),
        .status(status), .rx_valid(rx), .take(issue), .tx(stale || t==10),
        .answer(stale ? old_data : fresh_data), .load(1'b0), .address(8'b0),
        .word(32'b0), .store(1'b0), .addr(8'b0), .store_high(1'b0), .value(8'b0));
    always @* if (t != 0) begin
        assert(ok && rx == issue);
        assert(driving == (t == 11 || t == 12));
        if (driving) assert(reply == fresh_data[0]);
        assert(status[2] == (t >= 3 && t <= 4 + lag));
        assert(status[3] == (t >= 4));
        assert(!status[4]);
    end
endmodule

module mirror(input wire clk);
    (* anyconst *) reg [3:0] entry, writer;
    (* anyconst *) reg outside_table;
    (* anyconst *) reg [7:0] value;
    reg [5:0] t = 0;
    always @(posedge clk) t <= t+1'b1;
    // Load all eight packed rows at 1..8, resetting validity first. Two
    // reads of the same symbolic entry. A symbolic store coincides with
    // acceptance at 16, so the first reply must still use the old byte.
    wire [2:0] pair = t-1;
    wire [31:0] word = {8'b0,4'hb,pair,1'b1,8'b0,4'hb,pair,1'b0};
    wire [7:0] addr = outside_table ? 8'd247 : 8'd255 - writer[3:1];
    wire [5:0] phase = t >= 36 ? t-26 : t;
    wire cs = phase < 10 || phase > 33;
    wire [1:0] in_bit = (phase-10) >> 1;
    wire [2:0] out_bit = (phase-18) >> 1;
    wire [6:0] pins = {4'b0,cs,!cs && !phase[0],entry[~in_bit]};
    wire [127:0] cfg = {8'd64,17'd0,1'b1,3'd4,3'd4,16'hff00,16'hff00,
                        32'd0,8'd0,24'h073688};
    wire ok, driving, reply;
    wire [7:0] expected = t >= 36 && !outside_table && writer == entry ? value : {4'hb,entry};
    reaction dut(.clk(clk), .clear(t==0), .active(t>=9), .new_image(1'b0),
        .cfg(cfg), .cfg_ok(ok), .pins(pins), .driving(driving), .reply(reply),
        .take(1'b0), .tx(1'b0), .answer(8'b0),
        .load(t>=1 && t<=8), .address(8'd255 - pair), .word(word),
        .store(t==16), .addr(addr), .store_high(writer[0]), .value(value));
    always @* if (t != 0) begin
        assert(ok == (t >= 9));
        assert(driving == (phase >= 17 && phase <= 33));
        if (phase >= 18 && phase <= 32 && !phase[0])
            assert(reply == expected[~out_bit]);
    end
endmodule
`default_nettype wire

`default_nettype none
module preload(input wire clk, clear, new_image, load, input wire [7:0] addr);
    reg started = 0;
    reg [7:0] visited = 0;
    wire reset = clear || !started;
    always @(posedge clk) begin
        started <= 1;
        if (reset || new_image) visited <= 0;
        else if (load && addr >= 248) visited <= visited | (8'b1 << (255-addr));
    end
    wire ok;
    reaction dut(.clk(clk), .clear(reset), .active(1'b0), .new_image(new_image),
        .cfg({8'd64,17'd0,1'b1,3'd4,3'd4,16'hff00,16'hff00,32'd0,8'd0,24'h073688}),
        .cfg_ok(ok), .pins(7'b0), .take(1'b0), .tx(1'b0), .answer(8'b0),
        .load(load), .address(addr), .word(32'b0), .store(1'b0),
        .addr(8'b0), .store_high(1'b0), .value(8'b0));
    always @* if (started) assert(ok == (&visited));
endmodule

module filter_single(input wire clk);
    reg [4:0] t = 0;
    always @(posedge clk) t <= t+1'b1;
    (* anyconst *) reg [2:0] noise;
    (* anyconst *) reg data;
    // A one-sample excursion on any combination of CS/clock/data must
    // not preempt the subsequent sustained request or change its reply.
    wire [2:0] raw = t == 7 ? noise : {t < 4 || t >= 17,t >= 12 && t <= 14,data};
    wire driving, reply;
    wire [7:0] status;
    reaction dut(.clk(clk), .clear(t==0), .active(t!=0), .new_image(1'b0),
        .cfg({8'd64,17'd0,1'b1,6'd0,16'hff00,16'hff00,32'd0,8'd0,24'h800688}),
        .pins({4'b0,raw}), .driving(driving), .reply(reply), .status(status),
        .take(1'b0), .tx(1'b0), .answer(8'b0), .load(1'b0), .address(8'b0),
        .word(32'b0), .store(1'b0), .addr(8'b0), .store_high(1'b0), .value(8'b0));
    always @* if (t != 0) begin
        assert(driving == (t >= 15 && t < 20));
        if (driving) assert(reply == data);
        assert(status[5:2] == 0);
    end
endmodule

module timeout_guard(input wire clk);
    reg [4:0] t = 0;
    always @(posedge clk) t <= t+1'b1;
    // CS stays asserted after the command. Release after exactly five
    // quiet ticks, and ignore later sample edges until deselection.
    wire driving;
    wire [7:0] status;
    wire [6:0] pins = {4'b0,t<2,t>=2 && t!=9,1'b1};
    reaction dut(.clk(clk), .clear(t==0), .active(t!=0), .new_image(1'b0),
        .cfg({8'd5,17'd0,1'b1,6'd0,16'hff00,16'hff00,32'd0,8'd0,24'h000688}),
        .pins(pins), .driving(driving), .status(status),
        .take(1'b0), .tx(1'b0), .answer(8'b0), .load(1'b0), .address(8'b0),
        .word(32'b0), .store(1'b0), .addr(8'b0), .store_high(1'b0), .value(8'b0));
    always @* if (t != 0) begin
        assert(driving == (t >= 3 && t <= 7));
        assert(status[5] == (t >= 8));
    end
endmodule
`default_nettype wire
