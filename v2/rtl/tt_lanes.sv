`default_nettype none
// The chip. GROUPS groups of up to LANES lanes, seven pins on uio[6:0], and a host on ui, uo and uio[7].
//
// Fast host, one byte on every clock, in step with it. With uio[7] low, ui is a command:
//   00 nothing, also in the middle of an image     01 stop and clear     10 begin an image     03 from now on the host is slow, until the next reset
//   02 start. Only after a complete image: nothing half sent, a section 20, and at least one program. A group without a program stays idle
//   60 read: uo shows the next byte of the records on this clock, and the one after it on the next. On any other command but 70 + g, uo shows the same byte
//      again and stays there. 0 in place of a header means that no record is waiting
//   70 + g         uo shows {stopped for a fault, came late, lost a record, room for a word, busy} of group g
// With uio[7] high, ui is data. After 10 it belongs to the image, otherwise it is a message to the running chip.
//
// Slow host, at any speed and with no common clock. ui counts as one byte each time uio[7] changes, in either direction. ui must be there before the change and
// stay for 4 clocks after it, and changes are at least 5 clocks apart. The byte is a command if its top bit is set and no section or message is half sent, and
// means the same as above: 81 clear, 90 begin an image, 82 start, E0 read, F0 + g status. Anything else is data. uo shows the answer to the newest E0 or F0 + g
// from 4 clocks after the change, and holds still until the next. The way in: hold ui at 03 while reset ends, and then keep uio[7] low for at least 4 clocks.
//
// Image: sections of {where, address, count (0 is 256)} and then the words, low byte first.
//   where 00 + g   memory of group g, four bytes a word. The last section of a group must start at address 0 and hold its program. Data goes before it
//   where 20       the three bytes: level of each pin, pins to drive, and lanes minus one, two bits a group (address 0, count 1)
// Record: header {two values, kind from 1 to 7 in 3 bits, group in 2, lane in 2}, the clock it was made in two bytes, and one or two values of two bytes.
// Every group holds four records. One that finds no place is lost, because a lane never waits for the host.
// Message: {00 + g, low, high} sends a word to group g. {10 + n, low, high} writes shared register n.
module tt_um_lanes #(
    parameter integer GROUPS = 3,
    parameter integer LANES = 4,
    parameter integer VARIANT = 3
) (
    input wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input wire [7:0] uio_in,
    output wire [7:0] uio_out, uio_oe,
    input wire ena, clk, rst_n
);
    localparam integer PINS = 7;
    localparam integer GW = GROUPS > 4 ? 3 : 2;
    reg slow, strobe_meta, strobe, strobe_before;
    reg [1:0] header;                       // bytes of the section or message header seen so far
    wire fresh = !slow || strobe != strobe_before;      // ui holds a new byte on this clock
    wire is_data = slow ? header != 0 || !ui_in[7] : uio_in[7];
    wire command = fresh && !is_data;
    wire [7:0] code = {ui_in[7] && !slow, ui_in[6:0]};
    wire reset = !rst_n || !ena;
    wire clear = reset || (command && code == 8'h01);
    always @(posedge clk) begin
        strobe_meta <= uio_in[7];
        strobe <= strobe_meta;
        strobe_before <= strobe;
        if (reset) slow <= 0;
        else if (command && code == 8'h03 && !strobe) slow <= 1;       // only once the fall of uio[7] has gone by, or it would count as a byte
    end

    // ---------------------------------------------------------------- pins
    reg run;
    reg [PINS-1:0] meta, sensed, earlier, level, enable;     // meta may be undecided for a while, so nothing but sensed may listen to it
    wire [PINS-1:0] moved = sensed ^ earlier;
    reg [15:0] edge_at [0:PINS-1];
    wire [PINS*16-1:0] edges;
    for (genvar i = 0; i < PINS; i = i + 1) begin : pin_edges
        assign edges[i*16 +: 16] = edge_at[i];
    end
    // A complete section 30 opts into the V2 interface. The host loads
    // this section only while stopped. Reset and deselection remove ownership.
    reg [127:0] profile;
    reg profile_seen, profile_valid, bad_config;
    wire [7:0] reaction_status;
    wire [6:0] owned;
    wire reply, driving, config_ok, accept, tx_valid, rx_valid;
    wire [7:0] tx_byte;
    wire [15:0] rx_word;
    wire table_store, table_high;
    wire [7:0] table_address, table_value;
    wire [6:0] cpu_drive = enable & ~owned;
    assign uio_out = {1'b0, (level & ~owned) | ({7{reply}} & owned)};
    assign uio_oe = {1'b0, (cpu_drive | ({7{driving}} & owned)) & {PINS{run}}};

    reg [15:0] clock;
    reg [1:0] turns [0:GROUPS-1];
    reg [15:0] shared_q [0:7];
    wire [8*16-1:0] shared;
    for (genvar i = 0; i < 8; i = i + 1) begin : shared_wires
        assign shared[i*16 +: 16] = shared_q[i];
    end

    // ---------------------------------------------------------------- loader and messages
    reg image;                              // data belongs to an image
    reg [5:0] where;
    reg [7:0] address, count;
    reg [1:0] part;
    reg [23:0] bytes;
    reg whole, configured;                  // this section started at address 0, and the settings have arrived
    reg [GROUPS-1:0] loaded;                // groups with a complete program. What an earlier image left in the others must not run
    wire start = command && code == 8'h02;
    wire begin_image = command && code == 8'h10;
    wire payload = fresh && is_data && image && header == 3;
    wire program_word = payload && where[5:4] == 0 && part == 3;
    wire message = fresh && is_data && !image && run && header == 2;
    wire [15:0] message_word = {ui_in, bytes[7:0]};
    wire cfg_word = payload && where == 6'h30 && part == 3;
    wire first_byte = fresh && is_data && image && header == 0;
    wire new_image = begin_image && !run;
    wire profile_ok = !bad_config && (!profile_seen || (profile_valid && config_ok && loaded[0]));
    always @(posedge clk) begin
        if (clear || new_image) begin
            profile_seen <= 0;
            profile_valid <= 0;
            bad_config <= 0;
            profile <= 0;
        end else begin
            if (first_byte) begin
                if (ui_in == 8'h30) begin
                    if (profile_seen) bad_config <= 1;
                    profile_seen <= 1;
                end else if (ui_in == 8'h20) begin
                    if (configured) bad_config <= 1;
                end else if (int'(ui_in) >= GROUPS) bad_config <= 1;
            end
            if (fresh && is_data && image && where == 6'h20) begin
                if ((header == 1 && ui_in != 0) || (header == 2 && ui_in != 1)) bad_config <= 1;
                if (header == 3 && part == 2)
                    for (int g = 0; g < GROUPS; g = g + 1)
                        if (ui_in[2*g +: 2] == 2'b10) bad_config <= 1;
            end
            if (fresh && is_data && image && where == 6'h30) begin
                if ((header == 1 && ui_in != 0) || (header == 2 && ui_in != 4)) bad_config <= 1;
                if (cfg_word) begin
                    profile <= {ui_in,bytes,profile[127:32]};
                    if (count == 1) profile_valid <= 1;
                end
            end
        end
    end
    always @(posedge clk) begin
        if (clear) begin
            run <= 0;
            image <= 0;
            header <= 0;
            part <= 0;
            configured <= 0;
            loaded <= 0;
            count <= 0;                             // only so that a simulation of the gates knows its value
            for (int i = 0; i < GROUPS; i = i + 1) turns[i] <= 0;
        end else if (!fresh) begin
            // a slow host has nothing new
        end else if (!is_data) begin
            if (code == 8'h03) header <= 0;         // a slow host starts at the beginning of something, whatever came before
            if (begin_image && !run) begin
                image <= 1;
                header <= 0;
                part <= 0;
                configured <= 0;
                loaded <= 0;
            end else if (start && !run) begin
                run <= image && configured && |loaded && header == 0 && part == 0 && profile_ok;
                image <= 0;
                header <= 0;
                part <= 0;
            end
        end else if (image) begin
            if (header == 0) where <= ui_in[5:0];
            if (header == 1) begin
                address <= ui_in;
                whole <= ui_in == 0;
                for (int g = 0; g < GROUPS; g = g + 1) if (where == g[5:0]) loaded[g] <= 0;
            end
            if (header == 2) count <= ui_in;
            if (header != 3) header <= header + 1'b1;
            else begin
                bytes <= {ui_in, bytes[23:8]};
                part <= part + 1'b1;
                if (where[5:4] == 2) begin
                    if (part == 2) begin
                        for (int i = 0; i < GROUPS && i < 4; i = i + 1) turns[i] <= ui_in[2*i +: 2];
                        header <= 0;
                        part <= 0;
                        configured <= 1;
                    end
                end else if (program_word || cfg_word) begin
                    part <= 0;
                    address <= address + 1'b1;
                    count <= count - 1'b1;
                    if (count == 1) begin
                        header <= 0;
                        for (int g = 0; g < GROUPS; g = g + 1) if (whole && where == g[5:0]) loaded[g] <= 1;
                    end
                end
            end
        end else begin
            if (header == 0) where <= ui_in[5:0];
            if (header == 1) bytes[7:0] <= ui_in;
            header <= header == 2 ? 2'd0 : header + 1'b1;
        end
    end
    wire [31:0] loaded_word = {ui_in, bytes};

    // ---------------------------------------------------------------- groups
    wire [PINS-1:0] pin_set [0:GROUPS-1], pin_high [0:GROUPS-1], pin_float [0:GROUPS-1];
    wire [GROUPS-1:0] share_put, share_post;
    wire [2:0] share_index [0:GROUPS-1];
    wire [15:0] share_value [0:GROUPS-1];
    wire [7:0] state_byte [0:GROUPS-1];
    wire [GROUPS-1:0] has;
    wire [53:0] oldest [0:GROUPS-1];        // {two values, kind, lane, clock, second value, first value}
    wire reads = command && code == 8'h60;
    reg [GW-1:0] who, turn;                 // the group being read, and the one to try first afterwards
    reg [2:0] at;
    wire [GROUPS-1:0] pop;
    for (genvar g = 0; g < GROUPS; g = g + 1) begin : groups
        wire [7:0] addr;
        wire [31:0] word;
        wire [15:0] store_value, record_low, record_high;
        wire store, store_high, record, record_wide, sent_take, busy;
        wire [2:0] record_kind;
        wire [1:0] record_lane;
        wire [LANES-1:0] fault, late;
        reg [2:0] used;
        reg [1:0] head, tail;
        reg sent_valid, lost;
        reg [15:0] sent_word;
        reg [53:0] records [0:3];

        wire took, sent;
        wire [7:0] answer;
        if (g == 0) begin : responder
            assign accept = took;
            assign tx_valid = sent;
            assign tx_byte = answer;
            assign table_store = store;
            assign table_high = store_high;
            assign table_address = addr;
            assign table_value = store_value[7:0];
        end
        lane_group #(.LANES(LANES), .PINS(PINS)) lanes(
            .clk(clk), .run(run && loaded[g]), .turns(turns[g]), .clock(clock), .sensed(sensed), .moved(moved), .edges(edges), .shared(shared),
            .addr(addr), .word(word), .store(store), .store_high(store_high), .store_value(store_value),
            .pin_set(pin_set[g]), .pin_high(pin_high[g]), .pin_float(pin_float[g]),
            .share_put(share_put[g]), .share_post(share_post[g]), .share_index(share_index[g]), .share_value(share_value[g]),
            .record(record), .record_wide(record_wide), .record_kind(record_kind), .record_lane(record_lane),
            .record_low(record_low), .record_high(record_high),
            .rx_valid(g == 0 && rx_valid), .rx_word(g == 0 ? rx_word : 16'b0), .rx_take(took),
            .tx_valid(sent), .tx_byte(answer),
            .sent_valid(sent_valid), .sent_word(sent_word), .sent_take(sent_take), .fault(fault), .late(late), .busy(busy));

        // The memory latches its address on the clock edge that ends the cycle.
        wire load = program_word && where[3:0] == g;
        lane_memory memory(.clk(clk), .write(load || store), .addr(load ? address : addr), .in(load ? loaded_word : {2{store_value}}),
                           .mask({{16{load || store_high}}, {16{load || !store_high}}}), .out(word));

        assign has[g] = used != 0;
        assign oldest[g] = records[head];
        wire keep = record && !used[2];
        always @(posedge clk) begin
            if (!run) begin
                used <= 0;
                head <= 0;
                tail <= 0;
                lost <= 0;
            end else begin
                if (record && used[2]) lost <= 1;
                if (keep) records[tail] <= {record_wide, record_kind, record_lane, clock, record_high, record_low};
                if (keep) tail <= tail + 1'b1;
                if (pop[g]) head <= head + 1'b1;
                used <= used + {2'd0, keep} - {2'd0, pop[g]};
            end
            if (!run) sent_valid <= 0;
            else if (message && where[5:4] == 0 && where[3:0] == g) sent_valid <= 1;
            else if (sent_take) sent_valid <= 0;
            if (message && where[5:4] == 0 && where[3:0] == g) sent_word <= message_word;
        end
        assign state_byte[g] = {3'd0, |fault, |late, lost, !sent_valid, busy};
    end

    reaction #(.VARIANT(VARIANT)) engine(
        .clk(clk), .clear(clear), .new_image(new_image), .active(run && profile_valid),
        .cfg(profile), .cfg_ok(config_ok), .status(reaction_status), .pins(sensed),
        .owned(owned), .reply(reply), .driving(driving),
        .load(program_word && where == 0), .address(address), .word(loaded_word),
        .store(table_store), .store_high(table_high), .addr(table_address), .value(table_value),
        .rx_valid(rx_valid), .rx_word(rx_word), .take(accept), .tx(tx_valid), .answer(tx_byte));

    // ---------------------------------------------------------------- what the groups ask for, combined
    reg [PINS-1:0] next_level, next_enable;
    reg [15:0] next_shared [0:7];
    always @* begin
        next_level = level;
        next_enable = enable;
        for (int g = GROUPS-1; g >= 0; g = g - 1)       // the lowest group wins
            for (int p = 0; p < PINS; p = p + 1)
                if (pin_set[g][p]) begin
                    next_level[p] = pin_float[g][p] ? level[p] : pin_high[g][p];    // letting go leaves the level alone, so that a high pin cannot dip
                    next_enable[p] = !pin_float[g][p];
                end
        // A register keeps its value unless someone puts a new one. Whatever is put or posted on this clock is combined with OR.
        for (int n = 0; n < 8; n = n + 1) begin
            next_shared[n] = shared_q[n];
            for (int g = 0; g < GROUPS; g = g + 1)
                if (share_put[g] && share_index[g] == n[2:0]) next_shared[n] = 0;
            if (message && where[5:4] == 1 && where[2:0] == n[2:0]) next_shared[n] = 0;
            for (int g = 0; g < GROUPS; g = g + 1)
                next_shared[n] = next_shared[n] | (share_value[g] & {16{(share_put[g] || share_post[g]) && share_index[g] == n[2:0]}});
            next_shared[n] = next_shared[n] | (message_word & {16{message && where[5:4] == 1 && where[2:0] == n[2:0]}});
        end
    end
    always @(posedge clk) begin
        meta <= uio_in[PINS-1:0];
        sensed <= meta;
        earlier <= sensed;
        if (clear) begin
            level <= uio_out[6:0] & uio_oe[6:0]; // hold the actual driven value across release
            enable <= 0;
        end else if (payload && where[5:4] == 2) begin
            if (part == 0) level <= ui_in[PINS-1:0];
            if (part == 1) enable <= ui_in[PINS-1:0];
        end else if (run) begin
            level <= next_level;
            enable <= next_enable;
        end
        clock <= run ? clock + 1'b1 : 16'd0;
        for (int i = 0; i < PINS; i = i + 1)
            if (!run) edge_at[i] <= 0;
            else if (moved[i]) edge_at[i] <= clock;
        for (int n = 0; n < 8; n = n + 1) shared_q[n] <= run ? next_shared[n] : 16'd0;
    end

    // ---------------------------------------------------------------- records, one byte at a time
    reg [GW-1:0] first;
    always @* begin
        first = turn;
        for (int i = GROUPS-1; i >= 0; i = i - 1)
            for (int g = 0; g < GROUPS; g = g + 1)
                if (has[g] && (int'(turn) + i) % GROUPS == g) first = g[GW-1:0];
    end
    wire [GW-1:0] from = at == 0 ? first : who;
    wire [53:0] now = oldest[from];
    wire [3:0] lane_number = LANES == 1 ? {{(4-GW){1'b0}}, from} : {from[1:0], now[49:48]};
    reg [7:0] stream;
    always @* begin
        case (at)
            0: stream = |has ? {now[53:50], lane_number} : 8'd0;
            1: stream = now[39:32];
            2: stream = now[47:40];
            3: stream = now[7:0];
            4: stream = now[15:8];
            5: stream = now[23:16];
            default: stream = now[31:24];
        endcase
    end
    wire ends = at == (now[53] ? 3'd6 : 3'd4);
    for (genvar g = 0; g < GROUPS; g = g + 1) begin : pops
        assign pop[g] = reads && ends && from == g;
    end
    always @(posedge clk) begin
        if (!run) begin
            at <= 0;
            who <= 0;
            turn <= 0;
        end else if (reads && |has) begin
            who <= from;
            at <= ends ? 3'd0 : at + 1'b1;
            if (ends) turn <= int'(from) == GROUPS-1 ? '0 : from + 1'b1;
        end
    end
    reg [7:0] status;
    always @* begin
        status = ui_in[2:0] == 7 ? {bad_config || (profile_seen && !profile_ok), reaction_status[6:0]} : 0;
        for (int g = 0; g < GROUPS; g = g + 1) if (ui_in[2:0] == g[2:0]) status = state_byte[g];
    end
    wire asks = !is_data && code[7:3] == 5'b01110;
    reg [7:0] shown;                        // what a slow host sees
    always @(posedge clk) begin
        if (reset) shown <= 0;
        else if (fresh && (asks || reads)) shown <= asks ? status : stream;
    end
    assign uo_out = slow ? shown : asks ? status : stream;
endmodule

// 256 words of 32 bits. One macro of the foundry.
module lane_memory (
    input wire clk, write,
    input wire [7:0] addr,
    input wire [31:0] in, mask,
    output wire [31:0] out
);
    RM_IHPSG13_1P_256x32_c2_bm_bist macro_i (
        .A_CLK(clk), .A_MEN(1'b1), .A_WEN(write), .A_REN(!write), .A_ADDR(addr), .A_DIN(in), .A_DLY(1'b1), .A_DOUT(out), .A_BM(mask),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(32'd0),
        .A_BIST_BM(32'd0));
endmodule
`default_nettype wire
