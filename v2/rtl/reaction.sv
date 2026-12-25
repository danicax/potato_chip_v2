`default_nettype none
// A profile is immutable while running. pins already passed through the
// wrapper's two synchronizer stages. No information about the next edge
// enters the datapath other than the configured minimum turnaround.
module reaction #(parameter integer VARIANT = 3) (
    input wire clk, clear, new_image, active,
    input wire [127:0] cfg, output wire cfg_ok, output wire [7:0] status,
    input wire [6:0] pins, output wire [6:0] owned,
    output wire reply, driving,
    input wire load, input wire [7:0] address, input wire [31:0] word,
    input wire store, store_high, input wire [7:0] addr, value,
    output wire rx_valid, output wire [15:0] rx_word, input wire take, tx,
    input wire [7:0] answer
);
    localparam EXT = VARIANT >= 3;
    localparam TABLE = VARIANT >= 2;
    wire [2:0] di = EXT ? cfg[2:0] : 3'd0;
    wire [2:0] ck = EXT ? cfg[5:3] : 3'd1;
    wire [2:0] cs = EXT ? cfg[8:6] : 3'd2;
    wire [2:0] dout = EXT ? cfg[11:9] : 3'd3;
    wire [3:0] last_in = EXT ? cfg[15:12] : 4'd7;
    wire [2:0] last_out = EXT ? cfg[18:16] : 3'd7;
    wire negative = EXT && cfg[19];
    wire little = EXT && cfg[20];
    wire high_select = EXT && cfg[21];
    wire drain = EXT && cfg[22];
    wire filter_on = EXT && cfg[23];
    wire [7:0] budget = cfg[31:24];
    wire [15:0] route = cfg[47:32], pred = cfg[63:48];
    wire [7:0] timeout = cfg[127:120];
    wire armed = VARIANT != 0 && cfg[102];
    wire use_table = cfg[102] && (cfg[98] || cfg[101]);
    reg [7:0] bytes [0:15];
    reg [7:0] initialized;
    // Each loader write installs two bytes from the true SRAM image.
    // A committed runtime store is visible to a lookup on the next edge.
    always @(posedge clk) begin
        if (clear || new_image) initialized <= 0;
        else if (TABLE && load && &address[7:3]) begin
            initialized[~address[2:0]] <= 1;
            bytes[{~address[2:0],1'b0}] <= word[7:0];
            bytes[{~address[2:0],1'b1}] <= word[23:16];
        end else if (TABLE && active && store && &addr[7:3])
            bytes[{~addr[2:0],store_high}] <= value;
    end
    wire unique_pins = di < 7 && ck < 7 && cs < 7 && dout < 7 &&
        di != ck && di != cs && di != dout && ck != cs && ck != dout && cs != dout;
    assign cfg_ok = unique_pins && cfg[119:103] == 0 &&
        (EXT || cfg[23:0] == 24'h077688) && (VARIANT != 0 || !cfg[102]) &&
        (!use_table || (TABLE && &initialized)) && timeout != 0;
    assign owned = active ? (7'b1 << dout) : 0;
    // A two-identical-sample filter is optional. Qualify all three inputs
    // together, so the sampled data belongs to the qualified edge.
    wire [2:0] raw = {pins[cs] ^ high_select, pins[ck] ^ negative, pins[di]};
    reg [2:0] sample, stable;
    reg prior, ready;
    wire [2:0] sampled = filter_on ? stable : raw;
    wire selected = !sampled[2];
    wire rise = selected && sampled[1] && !prior;
    wire fall = selected && !sampled[1] && prior;
    reg [3:0] nin;
    reg [2:0] nout;
    reg [15:0] bits;
    reg [7:0] shifter, acc, left, age;
    reg consumed, done, enabled, pending, waiting, discard, missed, collision, expired, aborted;
    wire [15:0] command = little ? bits | ({15'b0,sampled[0]} << nin) : {bits[14:0],sampled[0]};
    wire complete = active && ready && rise && !consumed && nin == last_in;
    wire accepted = complete && !pending;
    wire hit = accepted && armed && (command[7:0] & route[15:8]) == route[7:0];
    wire choose = (command[7:0] & pred[15:8]) == pred[7:0];
    wire [15:0] action = choose ? cfg[95:80] : cfg[79:64];
    wire [2:0] mode = choose ? cfg[101:99] : cfg[98:96];
    wire [7:0] transformed = (command[7:0] & action[15:8]) ^ action[7:0];
    wire [7:0] local_result = TABLE && mode[2] ? bytes[command[3:0]] :
        mode[0] ? transformed + acc : transformed;
    // A fall-through mailbox holds a miss until the responder takes it.
    // A cancelled miss owns its slot until the corresponding TX drains.
    reg [15:0] request;
    wire ask = accepted && !hit;
    assign rx_valid = active && (waiting || ask);
    assign rx_word = waiting ? request : command;
    wire grant = (pending && !waiting) || (rx_valid && take);
    wire emit_result = hit || (tx && grant);
    wire [7:0] result = hit ? local_result : answer;
    wire idle_limit = selected && !rise && !fall && age == timeout - 1'b1;
    wire out_bit = little ? shifter[0] : shifter[7];
    assign driving = active && enabled && !(drain && out_bit);
    assign reply = !drain && out_bit;
    assign status = {1'b0, aborted, expired, collision, missed, pending, active && ready, active};
    always @(posedge clk) begin
        sample <= raw;
        if (sample == raw) stable <= raw;
        prior <= sampled[1];
        if (!active || clear) begin
            sample <= 3'b100;
            stable <= 3'b100;
            prior <= 0;
            ready <= 0;
            nin <= 0;
            nout <= 0;
            bits <= 0;
            shifter <= 0;
            acc <= 0;
            consumed <= 0;
            done <= 0;
            enabled <= 0;
            pending <= 0;
            waiting <= 0;
            discard <= 0;
            missed <= 0;
            expired <= 0;
            collision <= 0;
            aborted <= 0;
            left <= 0;
            age <= 0;
        end else begin
            if (!selected && raw[2]) ready <= 1;
            if (rise || fall || !selected) age <= 0;
            else if (age < timeout) age <= age + 1'b1;
            if (!selected || !ready) begin
                if (ready && ((consumed && !done) || nin != 0)) aborted <= 1;
                nin <= 0;
                bits <= 0;
                nout <= 0;
                done <= 0;
                consumed <= 0;
                enabled <= 0;
            end else if (idle_limit) begin
                expired <= 1;
                consumed <= 1;
                done <= 1;
                enabled <= 0;
            end else begin
                if (rise && !consumed) begin
                    if (complete) begin
                        consumed <= 1;
                        nin <= 0;
                    end else begin
                        bits <= command;
                        nin <= nin + 1'b1;
                    end
                end else if (rise && enabled) begin
                    if (nout == last_out) done <= 1;
                    else nout <= nout + 1'b1;
                end
                if (fall && enabled && done) enabled <= 0;
                else if (fall && enabled && nout != 0)
                    shifter <= little ? shifter >> 1 : shifter << 1;
            end
            if (hit && mode[1]) acc <= local_result;
            if (ask) request <= command;
            if (ask || take) waiting <= ask && !take;
            if ((tx && !grant) || (complete && pending)) collision <= 1;
            if (emit_result) begin
                pending <= 0;
                discard <= 0;
                if (selected && !discard && !idle_limit && !(pending && rise)) begin
                    shifter <= little ? result : result << (7-last_out);
                    enabled <= 1;
                end else if (pending && rise) missed <= 1;
            end else if (ask || (pending && !discard)) begin
                pending <= 1;
                if (!selected || idle_limit || (pending && rise) || (ask ? budget : left) == 0) begin
                    discard <= 1;
                    missed <= 1;
                end else left <= (ask ? budget : left) - 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
