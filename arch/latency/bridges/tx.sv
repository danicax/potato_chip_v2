// Registered RX, direct TX when empty. The producer only stores unsent bytes.
module pipe2(input wire clk, run, push, input wire [7:0] data,
             input wire ready, output wire valid, output wire [7:0] head,
             output wire lost);
    reg [1:0] used;
    reg [7:0] first, last;
    assign valid = run && used != 0;
    assign head = first;
    wire pop = ready && valid;
    assign lost = run && push && used == 2 && !pop;
    wire put = push && !lost;
    always @(posedge clk) begin
        if (!run) used <= 0;
        else begin
            used <= used + {1'b0, put} - {1'b0, pop};
            if (pop && used == 2) first <= last;
            if (put) begin
                if (used == 0 || (used == 1 && pop)) first <= data;
                else last <= data;
            end
        end
    end
endmodule

module bridge(input wire clk, run, input wire rx, input wire [7:0] din,
              output wire valid, output wire [7:0] word, input wire take,
              input wire tx, input wire [7:0] result, input wire grant,
              output wire send, output wire [7:0] dout, output wire overflow);
    wire rloss, tloss;
    pipe2 r(clk, run, rx, din, take, valid, word, rloss);
    wire pending;
    wire [7:0] front;
    assign send = run && (pending || tx);
    assign dout = pending ? front : result;
    pipe2 t(clk, run, tx && (pending || !grant), result, grant, pending, front, tloss);
    reg loss;
    always @(posedge clk) loss <= run && (loss || rloss || tloss);
    assign overflow = loss;
endmodule
