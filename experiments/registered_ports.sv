`default_nettype none
// Reuse the seven firmware data registers for the next fast reply. A
// change of owner never selects a different source *after* these registers.
module registered_ports(
    input wire clk, clear, run, loading, driving, next_reply,
    input wire [1:0] part,
    input wire [6:0] host, owned, next_level, next_enable,
    output reg [6:0] level, enable,
    output wire [6:0] drive
);
    assign drive = ((enable & ~owned) | ({7{driving}} & owned)) & {7{run}};
    always @(posedge clk) begin
        if (clear) begin
            level <= level & drive;
            enable <= 0;
        end else if (loading) begin
            if (part == 0) level <= host;
            if (part == 1) enable <= host;
        end else if (run) begin
            level <= (next_level & ~owned) | ({7{next_reply}} & owned);
            enable <= next_enable;
        end
    end
endmodule
`default_nettype wire
