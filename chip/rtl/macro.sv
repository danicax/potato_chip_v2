// Shape of the foundry memory, for synthesis only. Its contents and timing come from the foundry's files.
(* blackbox *)
module RM_IHPSG13_1P_256x32_c2_bm_bist (
    input A_CLK, A_MEN, A_WEN, A_REN, A_DLY, A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
    input [7:0] A_ADDR, A_BIST_ADDR,
    input [31:0] A_DIN, A_BM, A_BIST_DIN, A_BIST_BM,
    output [31:0] A_DOUT
);
endmodule
