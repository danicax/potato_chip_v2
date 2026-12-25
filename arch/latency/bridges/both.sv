// Exactly-2-entry fallthrough queue: head (oldest) + skid (second).
// Invariant: v1 implies v0.
module bridge_ft2 (
    input  wire       clk,
    input  wire       run,
    input  wire       push,      // unstoppable source strobe
    input  wire [7:0] in,
    output wire       valid,
    output wire [7:0] out,
    input  wire       ready,     // may be high while !valid
    output wire       drop       // push while full, no pop
);
    reg       v0, v1;
    reg [7:0] head, skid;

    assign valid = run & (v0 | push);
    assign out   = v0 ? head : in;
    assign drop  = v1 & push & ~ready;

    always @(posedge clk) begin
        if (!run) begin
            v0 <= 1'b0;
            v1 <= 1'b0;
        end else begin
            v0 <= v1 | (v0 & push) | (v0 & ~ready) | (push & ~ready);
            v1 <= v1 ? (push | ~ready) : (v0 & push & ~ready);
        end
    end

    // Data needs no reset; loading into an unused slot is harmless.
    always @(posedge clk) begin
        if (ready | ~v0) head <= v1 ? skid : in;
        if (ready | ~v1) skid <= in;
    end
endmodule

module bridge (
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

    bridge_ft2 u_rx (
        .clk(clk), .run(run), .push(rx), .in(din),
        .valid(valid), .out(word), .ready(take), .drop(rx_drop)
    );

    bridge_ft2 u_tx (
        .clk(clk), .run(run), .push(tx), .in(result),
        .valid(send), .out(dout), .ready(grant), .drop(tx_drop)
    );

    always @(posedge clk)
        if (!run) ovf <= 1'b0;
        else      ovf <= ovf | rx_drop | tx_drop;

    assign overflow = ovf;
endmodule
