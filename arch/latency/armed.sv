// A firmware-written byte rule. All registers except the store are cleared
// while stopped. The lane writes the table before enabling its read action.
module armed #(parameter integer TABLE = 1) (
    input wire clk, run, put, input wire [2:0] index, input wire [15:0] value,
    input wire rx, input wire [7:0] din,
    output wire enabled, hit, output wire [7:0] answer
);
    reg [15:0] route, pred, action0, action1, control;
    reg [7:0] acc;
    reg [7:0] bytes [0:15];
    // A routing miss goes to the ordinary TAKE/PUT path.
    assign enabled = control[15];
    assign hit = rx && enabled && ((din & route[15:8]) == route[7:0]);
    wire choose = (din & pred[15:8]) == pred[7:0];
    wire [15:0] action = choose ? action1 : action0;
    wire [2:0] mode = choose ? control[5:3] : control[2:0];
    wire [7:0] transformed = (din & action[15:8]) ^ action[7:0];
    wire [7:0] sum = transformed + acc;
    assign answer = TABLE && mode[2] ? bytes[din[3:0]] : mode[0] ? sum : transformed;
    always @(posedge clk) begin
        if (!run) begin
            route <= 0;
            pred <= 0;
            action0 <= 0;
            action1 <= 0;
            control <= 0;
            acc <= 0;
        end else begin
            if (hit && mode[1]) acc <= answer;
            if (put) case (index)
                0: route <= value;
                1: pred <= value;
                2: action0 <= value;
                3: action1 <= value;
                4: if (TABLE) bytes[value[11:8]] <= value[7:0];
                5: control <= value;
                default: begin end
            endcase
        end
    end
endmodule
