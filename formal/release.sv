`default_nettype none
// One static profile per run. Any synchronized pins, firmware, host clear,
// lane updates and timing are allowed, including a clear during a high bit.
// The only modeled loader invariant is that an image cannot load while running.
module release_check(input wire clk, stop, start, take, tx, load, store, high,
    input wire [7:0] answer, addr, val, input wire [31:0] word,
    input wire [6:0] pins, host, lane_data, lane_enable, input wire [1:0] part);
    (* anyconst *) reg [127:0] cfg;
    reg seen = 0, run;
    wire clear = !seen || stop;
    wire [6:0] owned, level, enable, oe;
    wire driving, reply, next_reply;
    reaction engine(.clk(clk), .clear(clear), .active(run), .new_image(1'b0),
        .cfg(cfg), .pins(pins), .owned(owned), .driving(driving), .reply(reply),
        .next_reply(next_reply), .take(take), .tx(tx), .answer(answer), .load(load),
        .address(addr), .word(word), .store(store), .store_high(high), .addr(addr), .value(val));
    registered_ports bank(.clk(clk), .clear(clear), .run(run), .loading(!run && load),
        .part(part), .host(host), .owned(owned), .driving(driving), .next_reply(next_reply),
        // A firmware float never changes the selected data register.
        .next_level((lane_data & lane_enable) | (level & ~lane_enable)), .next_enable(lane_enable),
        .level(level), .enable(enable), .drive(oe));
    reg [6:0] old_level, old_oe;
    reg check_edge = 0, was_clear;
    always @(posedge clk) begin
        seen <= 1;
        run <= !clear && (run || start);
        old_level <= level;
        old_oe <= oe;
        was_clear <= clear;
        check_edge <= seen;
    end
    always @* begin
        if (seen) begin
            if (was_clear) assert(oe == 0);
            assert((oe & owned) == (owned & {7{driving}}));
            assert(((level ^ {7{reply}}) & oe & owned) == 0);
        end
        if (check_edge) assert(((old_level ^ level) & old_oe & ~oe) == 0);
    end
endmodule
`default_nettype wire
