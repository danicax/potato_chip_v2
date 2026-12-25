// One real four-lane S13 group and one 256x32 memory, driven by a test loader.
// A transaction is eight command bits followed by eight response bits, MSB
// first. Idle low, rising sample, falling shift. The master may elongate
// the turnaround. The host sets slack = turnaround in chip clocks minus 4.
module hybrid #(parameter integer ARM = 0) (
    input wire clk, run, load, input wire [7:0] address, input wire [31:0] image,
    input wire [1:0] turns, input wire [5:0] slack,
    input wire cs_n, sck, mosi,
    output wire miso, output reg oe, output wire error,
    output wire rx, take, emit_byte, hit, enabled, background, output reg missed,
    output wire [7:0] observed
);
    reg [2:0] meta, sync;
    reg prior;
    reg [4:0] count;
    reg [7:0] shifter;
    reg [6:0] bits;
    reg [5:0] left;
    reg pending, discard, collision;
    wire selected = !sync[2];
    wire rise = selected && !prior && sync[1];
    wire fall = selected && prior && !sync[1];
    wire [7:0] command = {bits, sync[0]};
    wire complete = rise && count == 7;
    assign rx = run && complete && !pending;
    assign miso = shifter[7];

    wire [7:0] addr, request, returned, action;
    wire [31:0] word;
    wire [15:0] value, store_value;
    wire [2:0] index;
    wire [3:0] fault, late;
    wire valid, send, put, overflow, store, store_high;
    reg [15:0] tick;
    always @(posedge clk) tick <= run ? tick + 1'b1 : 0;
    lane_memory memory(.clk(clk), .write(load || store), .addr(load ? address : addr),
        .in(load ? image : {2{store_value}}),
        .mask({{16{load || store_high}}, {16{load || !store_high}}}), .out(word));
    lane_group cpu(.clk(clk), .run(run), .turns(turns), .clock(tick),
        .sensed({4'b0,sync}), .moved(7'b0), .edges(112'b0), .shared(128'b0),
        .addr(addr), .word(word), .store(store), .store_high(store_high), .store_value(store_value),
        .sent_valid(valid), .sent_word({8'b0, request}), .sent_take(take),
        .share_put(put), .share_index(index), .share_value(value), .fault(fault), .late(late));
    assign background = put && index == 6;
    generate if (ARM != 0) begin : active
        armed #(.TABLE(ARM == 2)) rules(.clk(clk), .run(run), .put(put), .index(index),
            .value(value), .rx(rx), .din(command), .enabled(enabled), .hit(hit), .answer(action));
    end else begin : plain
        assign enabled = 1'b0;
        assign hit = 1'b0;
        assign action = 0;
    end endgenerate

    // One outstanding transaction. Consume and discard a tardy answer so
    // that it cannot drive a later frame. The queue is also tested under
    // independent stalls and bursts at both interfaces.
    wire grant = pending || rx;
    bridge fifo(.clk(clk), .run(run), .rx(rx && !hit), .din(command),
        .valid(valid), .word(request), .take(take),
        .tx(put && index == 7), .result(value[7:0]), .grant(grant), .send(send), .dout(returned),
        .overflow(overflow));
    assign emit_byte = hit || (send && grant);
    assign observed = hit ? action : returned;
    assign error = collision || overflow || (|fault) || (|late);

    always @(posedge clk) begin
        if (!run) begin
            meta <= 3'b100;
            sync <= 3'b100;
            prior <= 0;
            count <= 0;
            shifter <= 0;
            bits <= 0;
            left <= 0;
            pending <= 0;
            discard <= 0;
            oe <= 0;
            missed <= 0;
            collision <= 0;
        end else begin
            meta <= {cs_n, sck, mosi};
            sync <= meta;
            prior <= sync[1];
            missed <= 0;
            if ((complete && pending) || (hit && send) || (send && !grant)) collision <= 1;
            if (!selected) begin
                count <= 0;
                bits <= 0;
                oe <= 0;
            end else begin
                if (rise && count < 16) begin
                    count <= count + 1'b1;
                    if (count < 8) bits <= command[6:0];
                end
                if (fall && count > 8 && count < 16) shifter <= {shifter[6:0], 1'b0};
                if (fall && count == 16) oe <= 0;
            end
            if (emit_byte) begin
                pending <= 0;
                discard <= 0;
                if (selected && !discard) begin
                    shifter <= observed;
                    oe <= 1;
                end
            end else if (rx || (pending && !discard)) begin
                pending <= 1;
                if (!selected || (rx ? slack : left) == 0) begin
                    discard <= 1;
                    missed <= 1;
                end else left <= (rx ? slack : left) - 1'b1;
            end
        end
    end
endmodule
