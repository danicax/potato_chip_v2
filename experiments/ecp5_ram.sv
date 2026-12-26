module RM_IHPSG13_1P_256x32_c2_bm_bist (
    input A_CLK, A_MEN, A_WEN, A_REN, A_DLY, A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
    input [7:0] A_ADDR, A_BIST_ADDR,
    input [31:0] A_DIN, A_BM, A_BIST_DIN, A_BIST_BM,
    output reg [31:0] A_DOUT
);

    reg [15:0] lo[0:255],hi[0:255];
    always @(posedge A_CLK) begin
        if(A_MEN && A_WEN && A_BM[0]) lo[A_ADDR] <= A_DIN[15:0];
        if(A_MEN && A_WEN && A_BM[16]) hi[A_ADDR] <= A_DIN[31:16];
        if(A_MEN && A_REN) A_DOUT <= {hi[A_ADDR],lo[A_ADDR]};
    end
    // Checkpoint 10 ties off BIST and writes in entire 16-bit halves.
    // This adapter only implements the macro operations used by that top.
`ifndef SYNTHESIS
    always @(posedge A_CLK) begin
        if (A_BIST_EN !== 1'b0) $fatal(1, "unexpected BIST");
        if (A_MEN && A_WEN && (A_REN !== 1'b0 ||
            A_BM !== {{16{A_BM[16]}}, {16{A_BM[0]}}}))
            $fatal(1, "unsupported read/write or sub-halfword mask");
    end
`endif
endmodule
