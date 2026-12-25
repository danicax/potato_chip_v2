`default_nettype none
// Keep the firmware's requested enables separate from the output-enable
// flops. A preloaded pin belonging to the engine must stay high-Z at START.
module registered_oe(
    input wire clk, clear, run, starting, loading, next_driving, next_reply,
    input wire [1:0] part,
    input wire [6:0] host, owned, start_mask, next_level, next_enable,
    output reg [6:0] level, enable, drive
);
    always @(posedge clk) begin
        if (clear) begin
            level <= level & drive;
            enable <= 0;
            drive <= 0;
        end else if (run) begin
            level <= (next_level & ~owned) | ({7{next_reply}} & owned);
            enable <= next_enable;
            drive <= (next_enable & ~owned) | ({7{next_driving}} & owned);
        end else begin
            drive <= starting ? (enable & ~start_mask) : 7'b0;
            if (loading && part == 0) level <= host;
            if (loading && part == 1) enable <= host;
        end
    end
endmodule
`default_nettype wire
