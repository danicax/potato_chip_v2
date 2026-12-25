`default_nettype none
// One memory, and one, two or four lanes that take turns on it. arch/lanes.py is the reference for what every instruction does, and chip/asm.py describes the
// encoding. Instructions start at the bottom of the memory. Data lies in the upper half, from the top down, two words of 16 bits in each word of 32.
//
// Nothing in here waits for another group. The only signals shared between groups are pins, shared registers and the queue to the host, and all three leave
// as plain requests that are always accepted.
//
// One clock: the instruction word leaves the memory, is decoded and carried out, and the address of the next word is ready before the clock ends. With two or
// four lanes the next word belongs to another lane, whose address comes straight from a register.
//
// `ld` and `st` use the memory on the clock on which it would have fetched this lane's next instruction, so they cost one more turn and no other lane notices.
module lane_group #(
    parameter integer LANES = 4,
    parameter integer PINS = 7
) (
    input wire clk, run,                    // run low holds everything in its starting state
    input wire [1:0] turns,                 // lanes in use, minus one: 0, 1 or 3
    input wire [15:0] clock,                // counts clocks since run went high
    input wire [PINS-1:0] sensed,
    input wire [PINS-1:0] moved,            // pins whose `sensed` changed on this very clock, so that the clock of their newest edge is now
    input wire [PINS*16-1:0] edges,         // clock of the newest edge before that
    input wire [8*16-1:0] shared,
    // memory: an address, and either a read or a write of half a word
    output wire [7:0] addr,
    input wire [31:0] word,
    output wire store, store_high,
    output wire [15:0] store_value,
    // requests that are always accepted
    output reg [PINS-1:0] pin_set, pin_high, pin_float,
    output wire share_put, share_post,
    output wire [2:0] share_index,
    output wire [15:0] share_value,
    // records for the host, and words from it
    output wire record, record_wide,
    output wire [2:0] record_kind,
    output wire [1:0] record_lane,
    output wire [15:0] record_low, record_high,
    // V2 has a private reaction mailbox. TAKE and PUT remain host/shared operations.
    input wire rx_valid, input wire [15:0] rx_word,
    output wire rx_take, tx_valid, output wire [7:0] tx_byte,
    input wire sent_valid,
    input wire [15:0] sent_word,
    output wire sent_take,
    output reg [LANES-1:0] fault, late,
    output wire busy
);
    localparam [5:0]
        ADD=0, SUB=1, AND=2, OR=3, XOR=4, MOV=5, SHL=6, SHR=7, MASK=8, NOW=9, EDGE=10, WHEN=11, GET=12, LD=13, SET=14, TAKE=15,
        IFEQ=16, IFNE=17, IFLT=18, IFGE=19, IFAND=20, GOTO=21, BRANCH=22, CALL=23, WAITT=24, RET=25,
        DRIVE=32, SHIFT=33, DRIVET=34, SAMPLE=35, IN=36, SAMPLET=37, WAIT=38, CHANGE=39, UNTIL=40, RXALU=41, TXALU=42, RXIF=43, RXLD=44,
        HALT=48, SLEEP=49, LOAD8=50, LOOP=51, ST=52, PUT=53, POST=54, HOST=55;

    // ---------------------------------------------------------------- state of every lane
    reg [15:0] a [0:LANES-1], b [0:LANES-1], s [0:LANES-1];
    reg [3:0] age [0:LANES-1];              // clocks since the newest wait for a pin ended, up to 15
    reg [7:0] pc [0:LANES-1], link [0:LANES-1], target [0:LANES-1], literal [0:LANES-1];
    reg [11:0] delay [0:LANES-1];
    reg [LANES-1:0] stopped, last, linked;
    // ld and st: first `access` until the lane's turn on the memory, then `arrive` for one clock, the lane's own turn. target holds the address
    reg [LANES-1:0] access, arrive, storing, high_half;
    // waiting: for a pin, for a clock, or for both. At the clock it may also sample or drive
    reg [LANES-1:0] wait_pin, wait_time, at_sample, at_drive, then_pin;
    reg [2:0] w_pin [0:LANES-1];
    reg [1:0] w_level [0:LANES-1], w_reg [0:LANES-1];
    reg [3:0] loop_left [0:LANES-1], loop_length [0:LANES-1];   // instructions until the end of the loop, and from its first to its last
    reg [7:0] loop_more [0:LANES-1];
    assign busy = run && |(~stopped);

    // ---------------------------------------------------------------- whose turn it is
    localparam integer LW = LANES == 1 ? 1 : 2;
    wire [1:0] mask_ = LANES == 1 ? 2'd0 : turns;
    // Always equal to clock & mask_, clock + 1 & mask_, and 1 << cur, but ready at the start of the clock and close to where they are used. In the first layout the two low bits of
    // `clock` had to reach all three groups before anything else could begin, and that was the slowest path of the chip (S9b). chip/tests/test_turns.py proves that they are equal
    reg [LW-1:0] cur, nxt;
    reg [LANES-1:0] here;
    wire [LW-1:0] first = {{(LW-1){1'b0}}, 1'b1} & mask_[LW-1:0];
    always @(posedge clk) begin
        cur <= run ? nxt : {LW{1'b0}};
        nxt <= run ? (nxt + 1'b1) & mask_[LW-1:0] : first;
        for (int l = 0; l < LANES; l = l + 1) here[l] <= run ? (l == 0 ? here[mask_[LW-1:0]] : here[l-1] && l <= int'(mask_)) : l == 0;
    end

    // ---------------------------------------------------------------- waits, checked on every clock from registers only
    wire [LANES-1:0] waiting = wait_pin | wait_time;
    wire [LANES-1:0] on_pin, on_time, timeout, do_sample, do_drive;
    wire [7:0] idle_pc [0:LANES-1];
    wire [15:0] due [0:LANES-1];            // the register that a waiting lane compares with the clock, or that it stores
    for (genvar l = 0; l < LANES; l = l + 1) begin : waits
        assign due[l] = w_reg[l] == 0 ? a[l] : w_reg[l] == 1 ? b[l] : s[l];
        assign on_pin[l] = wait_pin[l] && sensed[w_pin[l]] == w_level[l][0];
        assign on_time[l] = wait_time[l] && clock == due[l];   // a wait begins only before its clock, so equality is enough
        assign timeout[l] = wait_pin[l] && on_time[l] && !on_pin[l];
        assign do_sample[l] = on_time[l] && at_sample[l];
        assign do_drive[l] = on_time[l] && at_drive[l];
        assign idle_pc[l] = timeout[l] ? target[l] : pc[l];
    end

    // ---------------------------------------------------------------- the one lane that may issue
    wire [5:0] op = word[25:20];
    wire [1:0] rsel = word[19:18], xsel = word[17:16];
    wire [7:0] label_ = {word[31:26], word[13:12]};
    wire [2:0] pin = word[10:8];
    wire [1:0] level = word[12:11];
    wire flag = word[14];
    reg [15:0] ra, rb, rs;
    always @* begin
        ra = 0;
        rb = 0;
        rs = 0;
        for (int l = 0; l < LANES; l = l + 1) begin
            ra = ra | (a[l] & {16{here[l]}});
            rb = rb | (b[l] & {16{here[l]}});
            rs = rs | (s[l] & {16{here[l]}});
        end
    end
    wire [15:0] r = rsel == 0 ? ra : rsel == 1 ? rb : rs;
    wire is_host = op == HOST;
    wire [15:0] x = xsel == 0 ? ra : xsel == 1 ? rb : xsel == 2 ? rs : {4'd0, is_host ? 4'd0 : word[11:8], word[7:0]};
    wire [7:0] base = xsel == 3 ? 8'd0 : xsel == 0 ? ra[7:0] : xsel == 1 ? rb[7:0] : rs[7:0];

    wire ready = run && !stopped[cur] && !waiting[cur] && !access[cur] && !arrive[cur] && delay[cur] == 0;
    wire receive_word = op == RXALU || op == RXIF || op == RXLD;
    wire no_word = (receive_word && !rx_valid) || (op == TAKE && !sent_valid);
    wire fused = op == RXALU || op == TXALU;
    wire [15:0] lhs = op == RXALU ? rx_word : r;
    reg [15:0] fused_value;
    always @* begin
        case (word[13:12])
            2'd0: fused_value = lhs + x;
            2'd1: fused_value = lhs & x;
            2'd2: fused_value = lhs | x;
            default: fused_value = lhs ^ x;
        endcase
    end
    wire issue = ready && !no_word;

    // One subtracter serves sub, every comparison and "has this clock passed"
    wire timed = op == WAITT || op == UNTIL || op == SAMPLET || op == DRIVET;
    wire [15:0] left_ = timed || op == WHEN ? clock : r;
    wire [15:0] right_ = timed ? r : op == WHEN ? {12'd0, age[cur]} : x;
    wire [16:0] diff = {1'b0, left_} - {1'b0, right_};
    wire same = left_ == right_;
    wire passed = !diff[15];
    wire pin_now = sensed[pin];
    wire pin_ok = pin_now == level[0];

    wire taken = (op == RXIF && |(rx_word & x)) || op == GOTO || op == CALL ||
                 (op == IFEQ && same) || (op == IFNE && !same) || (op == IFLT && diff[16]) || (op == IFGE && !diff[16]) ||
                 (op == IFAND && |(r & x)) || (op == BRANCH && last[cur] == level[0]) || (op == WAITT && !pin_ok && passed);
    wire returns = op == RET && linked[cur] && last[cur] == level[0];
    wire in_loop = loop_left[cur] != 0;
    wire rewinds = loop_left[cur] == 1 && loop_more[cur] != 0;
    wire [7:0] after = pc[cur] + 1'b1;
    wire [7:0] went = taken ? label_ : returns ? link[cur] : rewinds ? pc[cur] - {4'd0, loop_length[cur]} : after;
    assign addr = (nxt == cur && issue) ? went : access[nxt] ? target[nxt] : idle_pc[nxt];
    assign store = run && access[nxt] && storing[nxt];
    assign store_high = high_half[nxt];
    assign store_value = due[nxt];

    wire known = (op <= RET) || (op >= DRIVE && op <= RXLD) || (op >= HALT && op <= HOST);
    wire bad = !known || (op == CALL && linked[cur]);

    // ---------------------------------------------------------------- results
    wire [15:0] edge_time = moved[pin] ? clock : edges[pin*16 +: 16];
    reg [15:0] result;
    always @* begin
        case (op)
            ADD: result = r + x;
            SUB, WHEN: result = diff[15:0];
            AND: result = r & x;
            OR: result = r | x;
            XOR: result = r ^ x;
            MOV: result = x;
            SHL: result = r << x[3:0];
            SHR: result = r >> x[3:0];
            MASK: result = 16'd1 << x[3:0];
            NOW: result = clock;
            EDGE: result = edge_time;
            GET: result = shared[word[2:0]*16 +: 16];
            SET: result = word[15:0];
            TAKE: result = sent_word;
            RXIF: result = rx_word;
            RXALU, TXALU: result = fused_value;
            IN: result = {rs[14:0], pin_now};
            default: result = word[15:0];
        endcase
    end
    // A lane writes one register at a time: a result, or the word that its `ld` read from memory
    wire arrives = arrive[cur] && !storing[cur];
    wire writes = (issue && ((op <= TAKE && op != LD) || op == IN || fused || op == RXIF)) || arrives;
    wire [1:0] dest = arrives ? w_reg[cur] : op == IN ? 2'd2 : rsel;
    wire [15:0] written = !arrives ? result : high_half[cur] ? word[31:16] : word[15:0];
    wire samples_now = issue && (op == SAMPLE || op == IN || (op == SAMPLET && passed));

    wire [7:0] data_addr = base + (op == RXLD ? (rx_word[7:0] & word[7:0]) : word[7:0]);
    reg [LANES-1:0] reply_on_load;
    wire load_reply = run && arrives && reply_on_load[cur];
    wire forward = load_reply || (issue && fused && flag);
    assign rx_take = issue && receive_word;
    assign tx_valid = forward;
    assign tx_byte = written[7:0];
    assign share_put = issue && op == PUT;
    assign share_post = issue && op == POST;
    assign share_index = word[2:0];
    assign share_value = r;
    assign record = issue && is_host;
    assign record_wide = flag;
    assign record_kind = pin;
    assign record_lane = {{(2-LW){1'b0}}, cur};
    assign record_low = x;
    assign record_high = r;
    assign sent_take = issue && op == TAKE;

    // Pins. The lowest lane wins, whether it drives now or planned to drive on this clock.
    wire drives = issue && (op == DRIVE || op == SHIFT || (op == DRIVET && passed));
    wire [1:0] drive_level = op == SHIFT ? {literal[cur][7] && flag, literal[cur][7]} : level;
    integer p, m;
    always @* begin
        pin_set = 0;
        pin_high = 0;
        pin_float = 0;
        for (m = LANES-1; m >= 0; m = m - 1) begin
            if (do_drive[m]) begin
                pin_set[w_pin[m]] = 1;
                pin_high[w_pin[m]] = w_level[m][0];
                pin_float[w_pin[m]] = w_level[m][1];
            end
            if (drives && cur == m[LW-1:0]) begin
                pin_set[pin] = 1;
                pin_high[pin] = drive_level[0];
                pin_float[pin] = drive_level[1];
            end
        end
    end

    // ---------------------------------------------------------------- next state
    integer i;
    always @(posedge clk) begin
        for (i = 0; i < LANES; i = i + 1) begin
            if (!run) begin
                pc[i] <= 0;
                delay[i] <= 4;
                a[i] <= 0;
                b[i] <= i[15:0];
                s[i] <= 0;
                age[i] <= 0;
                stopped[i] <= i > {30'd0, mask_};
                fault[i] <= 0;
                late[i] <= 0;
                last[i] <= 0;
                linked[i] <= 0;
                literal[i] <= 0;
                wait_pin[i] <= 0;
                wait_time[i] <= 0;
                access[i] <= 0;
                arrive[i] <= 0;
                reply_on_load[i] <= 0;
                loop_left[i] <= 0;
                loop_more[i] <= 0;
            end else begin
                if (age[i] != 15) age[i] <= age[i] + 1'b1;
                // a wait that ends, and what it does as it ends
                if (wait_pin[i] && on_pin[i]) begin
                    wait_pin[i] <= 0;
                    wait_time[i] <= 0;
                    age[i] <= 1;
                end else if (on_time[i]) begin
                    wait_pin[i] <= 0;
                    wait_time[i] <= 0;
                    pc[i] <= idle_pc[i];
                    if (do_sample[i]) begin
                        last[i] <= sensed[w_pin[i]];
                        if (then_pin[i] && sensed[w_pin[i]] == w_level[i][0]) age[i] <= 1;
                        wait_pin[i] <= then_pin[i] && sensed[w_pin[i]] != w_level[i][0];
                    end
                end
                if (!waiting[i] && delay[i] != 0) delay[i] <= delay[i] - 1'b1;
                if (access[i] && nxt == i[LW-1:0]) access[i] <= 0;
                arrive[i] <= access[i] && nxt == i[LW-1:0];
                if (writes && here[i]) begin
                    if (dest == 0) a[i] <= written;
                    if (dest == 1) b[i] <= written;
                    if (dest == 2) s[i] <= written;
                end
                // the instruction
                if (issue && here[i]) begin
                    if (bad) begin
                        fault[i] <= 1;
                        stopped[i] <= 1;
                    end else begin
                        if (op != HALT) pc[i] <= went;
                        delay[i] <= op == SLEEP ? word[11:0] : ((op >= IFEQ && op <= WAITT) || op == RXIF) ? 12'd0 :
                                    (op == HOST && flag && word[31:26] == 0) ? 12'd1 : {6'd0, word[31:26]};
                        if (in_loop) begin
                            loop_left[i] <= rewinds ? loop_length[i] + 1'b1 : loop_left[i] - 1'b1;
                            if (rewinds) loop_more[i] <= loop_more[i] - 1'b1;
                        end
                        if (samples_now) last[i] <= pin_now;
                        case (op)
                            LD, ST, RXLD: begin
                                access[i] <= 1;
                                reply_on_load[i] <= op == RXLD && flag;
                            end
                            WAIT, CHANGE, WAITT: begin
                                w_pin[i] <= pin;
                                w_level[i] <= op == CHANGE ? {1'b0, !last[i]} : level;
                                if (op == CHANGE ? pin_now != last[i] : pin_ok) age[i] <= 1;
                                else if (op != WAITT || !passed) wait_pin[i] <= 1;
                                wait_time[i] <= op == WAITT && !pin_ok && !passed;
                            end
                            UNTIL: wait_time[i] <= !passed;
                            SAMPLET, DRIVET: begin
                                w_pin[i] <= pin;
                                w_level[i] <= level;
                                wait_time[i] <= !passed;
                                if (passed && !same) late[i] <= 1;
                                if (op == SAMPLET && passed && flag) begin
                                    if (pin_ok) age[i] <= 1;
                                    else wait_pin[i] <= 1;
                                end
                            end
                            CALL: begin
                                link[i] <= after;
                                linked[i] <= 1;
                                literal[i] <= word[11:4];
                            end
                            RET: linked[i] <= 0;
                            LOAD8: literal[i] <= word[11:4];
                            SHIFT: literal[i] <= {literal[i][6:0], 1'b0};
                            LOOP: begin
                                loop_left[i] <= word[3:0];
                                loop_length[i] <= word[3:0] - 1'b1;
                                loop_more[i] <= word[14:7];
                            end
                            HALT: stopped[i] <= 1;
                            default: begin end
                        endcase
                        target[i] <= op == LD || op == ST || op == RXLD ? {1'b1, ~data_addr[7:1]} : label_;
                        high_half[i] <= data_addr[0];
                        storing[i] <= op == ST;
                        w_reg[i] <= rsel;
                        at_sample[i] <= op == SAMPLET;
                        at_drive[i] <= op == DRIVET;
                        then_pin[i] <= op == SAMPLET && flag;
                    end
                end
            end
        end
    end
endmodule
`default_nettype wire
