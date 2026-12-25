// Two slots. Store the write pointer and occupancy; derive the read
// pointer. This avoids an X-pessimistic feedback path through the old
// independently mapped read-pointer reset when the chip starts.
module bridge_ring2 #(parameter BYPASS = 0) (
    input  wire       clk,
    input  wire       run,
    input  wire       push,
    input  wire [7:0] d,
    input  wire       ready,
    output wire       avail,
    output wire [7:0] q,
    output wire       drop
);
    reg [7:0] s0, s1;
    reg       full, wp, ne;

    wire rp = wp ^ (ne & ~full);
    wire room = ~full | ready;          // full implies an entry is offered
    wire [7:0] head = rp ? s1 : s0;
    wire offer;

    generate
        if (BYPASS) begin : g_bypass
            assign offer = ne | push;
            assign q     = ne ? head : d;
        end else begin : g_registered
            assign offer = ne;
            assign q     = head;
        end
    endgenerate

    wire pop = offer & ready;
    assign avail = run & offer;
    assign drop  = push & ~room;

    // Slot wp is free (or being popped) whenever room=1, so it may be
    // written speculatively; this keeps push out of the write enables.
    always @(posedge clk) begin
        if (room & ~wp) s0 <= d;
        if (room &  wp) s1 <= d;
    end

    always @(posedge clk) begin
        if (!run) begin
            full <= 1'b0;
            wp <= 1'b0;
            ne <= 1'b0;
        end else begin
            full <= (full && (!pop || push)) || (ne && push && !pop);
            wp <= wp ^ (push & room);
            ne <= full | (ne & ~pop) | (push & (ne | ~pop));
        end
    end
endmodule

module bridge(
    input  wire       clk, run,
    input  wire       rx,
    input  wire [7:0] din,
    output wire       valid,
    output wire [7:0] word,
    input  wire       take,
    input  wire       tx,
    input  wire [7:0] result,
    input  wire       grant,
    output wire       send,
    output wire [7:0] dout,
    output wire       overflow
);
    wire rx_drop, tx_drop;
    reg  ovf;

    bridge_ring2 #(.BYPASS(1)) u_rx (
        .clk(clk), .run(run), .push(rx), .d(din), .ready(take),
        .avail(valid), .q(word), .drop(rx_drop));

    bridge_ring2 #(.BYPASS(0)) u_tx (
        .clk(clk), .run(run), .push(tx), .d(result), .ready(grant),
        .avail(send), .q(dout), .drop(tx_drop));

    always @(posedge clk)
        if (!run) ovf <= 1'b0;
        else      ovf <= ovf | rx_drop | tx_drop;

    assign overflow = ovf;
endmodule
