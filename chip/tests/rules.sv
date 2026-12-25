`timescale 1ps/1ps
`default_nettype none
// What chip/MANUAL.md asks of a host, and what the proofs of the host side (evals/formal) take for granted, watched on a running chip.
// A second top module next to a test bench: live_tb.sv, or bench.sv with -DCHIP=bench.chip. It reads the chip's own view of the conversation,
// so that there is no second decoder to get wrong. One line for each time a rule is broken goes to the file +rules=PATH: the rule, the clock,
// and the byte that was on ui then, in hex. Two rules show another byte, and say so below. The last line says how much was watched.
//
// What the chip takes on a clock is judged on that clock:
//   slow_way_in        the chip takes command 03 on any clock but the first after reset (I-076). 83 from a slow host is the same command.
//                      Not named on the second clock after reset if the host asked for the way in on the first: a uio[7] that fell
//                      exactly 2 clocks before the end of reset can reach the chip one clock late, and the chip gets in then (I-117)
//   command_unknown    a command that the manual's table does not have, such as FF, 73, or 80 from a slow host
//   image_in_run       10 after 02 with no 01 between, also when every lane has ended. The chip ignores it and takes the image for messages (I-075)
//   read_after_clear   the chip takes a read or a question on the clock after it took 01 (I-074, I-108). A slow host that keeps its
//                      five clocks between changes cannot be that quick
//   first_clock        anything but 00, 01 or 02 as a command on the first clock after reset, or on the last clock that saw reset. The chip
//                      has no synchroniser for reset. If reset ends close to a clock edge, the chip can keep half of a 10 or of a data
//                      byte (I-096), and either of those two clocks can be the first that it acts on (I-115). 03 has its own rules, below.
//                      The line shows the byte of the first clock after reset. If that one is allowed, it shows the byte of the last
//                      clock that saw reset, which then is the one that broke the rule (I-133)
//   no_room            the chip takes the first byte of a word for `take` while the word before it still waits. Named there, whether or not
//                      a lane takes the old word before the last byte arrives (I-085, I-103). What the host knew is not watched: one
//                      that saw no room, sent all the same and was lucky is not named (I-112)
//   tag                a section or a message begins with a byte that the manual does not name (I-077)
//   settings           the settings section does not say address 0, count 1 (I-077)
//   kind_zero          a lane hands over a record of kind 0, which a host reads as "nothing waits" (I-071). The program's doing, not the host's.
//                      One line for each such record, so up to three on one clock (I-142).
//                      A lane hands over nothing unless the chip runs: proved on the lanes' Verilog by evals/formal/claude/quiet.sv
//
// A slow host has no clock in common with the chip. Its rules are therefore judged on the instants at which ui and uio[7] change, measured in
// periods of the chip's clock, and not on what the chip happened to sample. A change at exactly the limit keeps the rule. Everything that
// changes at one instant is judged together once that instant is over, so the verdict does not depend on the order in which a simulator
// handles it (I-094, I-098). Reset goes first: what changes during reset, or at the instant at which reset begins, is not judged.
//   reset_short        reset lasted less than 3 periods of the clock (I-097), measured from the instant at which it began to the instant
//                      at which it ended, and not in clock edges: an edge close to either end may or may not see it, so that only a
//                      reset of 3 periods is sure of 2 edges. A pulse between two edges, which the chip never sees, is named too (I-109).
//                      One line for each reset, also for several that end before two clock edges have told the period (I-119). The
//                      line shows what was on ui when the instant at which that reset ended was over (I-132)
//   way_in_short       the host asks for the slow way in (ui is 03 on the first clock after reset), and ui was not 03 all the way from 2 clocks
//                      before the end of reset until 4 clocks after it. One line if it was not there in time when reset ended, and one
//                      for each instant after that at which it changed
//   strobe_in_reset    ... and uio[7] was not low all through the last 2 clocks before the end of reset (I-072)
//   strobe_at_entry    ... and uio[7] moved less than 4 clocks after the end of reset: one line for each instant at which it did, also
//                      before the first clock, and beside strobe_in_reset if it was high when reset ended as well (I-141)
//   byte_moved         ui changed less than 4 clocks after uio[7] did, or at the same instant, so it was not there before the change
//   changes_too_close  uio[7] changed again less than 5 clocks after its last change
//
// All these times are counted in periods of the chip's clock, so they mean something only while the clock keeps its speed. That is
// watched too, wherever a time is judged: for a period of the clock in which reset was on at some time between its two edges, for a host
// that asked for the slow way in, and for a chip that is slow. What reset does at the instant of one of the two edges belongs to the
// period on the other side of that edge, so the verdict does not depend on which of the two a simulator takes first (I-130). A fast host
// long after reset may change its clock: nothing of what it does is measured in time.
//   clock_changed      a period of the clock is not as long as the one before it. The times in this report are then counted with the
//                      period that was the last one when each was judged, and are not to be relied on (I-118)
//
// Not watched: when a host looks at uo. The watcher sees what goes into the chip and nothing of what the host does with the answers.
// Not judged: anything but the length of the reset, as long as no clock edge has seen a reset. The chip's registers are unknown until then (I-114).
// Not judged: a fast host that changes ui or uio[7] at the instant of a rising clock edge. Which value the chip takes is then the simulator's choice.
`ifndef CHIP
`define CHIP live_tb.chip
`endif
module host_rules;
    reg later = 0;                                                          // a line of the clock `later_clock`, written when its instant is over (I-148)
    integer later_clock = 0;
    integer file, clock = 0, bytes = 0, records = 0, words = 0, shares = 0, reads = 0, asks = 0, broken = 0;
    reg [2047:0] path;
    reg [7:0] what = 0;                                                     // the byte on ui that the next report is about
    initial begin
        if (!$value$plusargs("rules=%s", path)) begin
            $display("host_rules: +rules=PATH is missing");
            $finish;
        end
        file = $fopen(path, "w");
    end
    reg earlier = 0;                                                        // the next report is about the byte on the last clock that saw reset
    reg [7:0] ui_before = 0;
    function void say(input [8*20-1:0] rule);
        begin
            $fdisplay(file, "%0s %0d %02h", rule, later ? later_clock : clock, earlier ? ui_before : what);
            broken = broken + 1;
        end
    endfunction

    wire clk = `CHIP.clk;
    wire reset = `CHIP.reset;
    wire [7:0] ui = `CHIP.ui_in;
    wire pin = `CHIP.uio_in[7];
    wire slow = `CHIP.slow;
    wire run = `CHIP.run;
    wire fresh = `CHIP.fresh;
    wire is_data = `CHIP.is_data;
    wire command = `CHIP.command;
    wire [7:0] code = `CHIP.code;
    wire message = `CHIP.message;
    wire [5:0] where = `CHIP.where;
    wire first_byte = fresh && is_data && `CHIP.header == 0;
    wire [2:0] record = {`CHIP.groups[2].record, `CHIP.groups[1].record, `CHIP.groups[0].record};
    wire [2:0] kind_zero = {`CHIP.groups[2].record_kind == 0, `CHIP.groups[1].record_kind == 0, `CHIP.groups[0].record_kind == 0};
    wire [2:0] waits = {`CHIP.groups[2].sent_valid, `CHIP.groups[1].sent_valid, `CHIP.groups[0].sent_valid};
    // the manual's table. 00 is what a fast host says when it has nothing to say. 03 has a rule of its own
    wire known = code == 8'h01 || code == 8'h02 || code == 8'h03 || code == 8'h10 || code == 8'h60 || (code >= 8'h70 && code <= 8'h72) || (code == 8'h00 && !slow);

    // ---------------------------------------------------------------- instants, for the slow host
    time edge_at = 0, period = 0, ui_at = 0, pin_at = 0, released = 0;      // the last rising edge of the clock, and the last change of each
    reg edged = 0, timed = 0;                                               // one rising edge has come, and two, which tell the period. Not read off the times: an edge at time 0 is an edge (I-131)
    time began = 0;                                                         // when the last reset began
    time waiting [$];                                                       // how long each reset was that has ended and has no verdict yet
    reg [7:0] waiting_ui [$];                                               // and what was on ui when the instant at which it ended was over (I-132)
    reg entering = 0;           // the host asked for the slow way in when this reset ended
    reg counted = 0;            // the chip is slow and uio[7] has changed since it got in, so pin_last is the instant of a byte
    // The instant that waits for its verdict: what changed at it, and reset at its end. The verdict comes before the next rising edge of the
    // clock is looked at, so it is written with the number of the clock that the instant belongs to.
    time instant = 0, pin_last = 0;
    reg ui_moved = 0, pin_moved = 0, reset_then = 1;
    reg [7:0] ui_then = 0;                                                  // ui at the end of that instant
    reg pin_then = 0;                                                       // and uio[7]
    reg reset_before = 1;                                                   // reset when the instant before this one was over: reset just before now
    // The way in is judged on the first clock after reset, by what the wires did around the end of reset. Kept until then: what was on
    // them when the instant at which reset ended was over, when each had last changed, and at how many instants each changed after
    // that one (I-141). Nothing more is counted from the first clock on, and the counts start again when the next reset ends
    reg freed = 0;              // reset ended at this instant, and what the wires show has not been put down yet
    reg waiting_way = 0;        // the first clock after reset came at the instant at which reset ended, and waits for that instant to be over
    reg free_pin = 0;
    reg [7:0] free_ui = 0;
    time free_pin_at = 0, free_ui_at = 0;
    integer pin_early = 0, ui_early = 0, k;
    reg [8:0] early [$];        // each of those changes in order: 1 for uio[7] or 0 for ui, and the byte on ui when its instant was over (I-149)
    reg [8:0] change;
    // The first clock after the end of a reset is still to come. Only until then are those changes kept: a host may talk for as long as it
    // likes without another reset, and every one of its changes was put down for nobody (I-182)
    reg first_due = 0;
    // The length of a reset gets its verdict when the instant at which it ended is over, like everything else, so a clock edge at that
    // very instant has told its period whichever of the two the simulator took first (I-118). Before two clock edges nobody knows the
    // period: those resets wait, each for a line of its own (I-119)
    function void width;
        if (timed) while (waiting.size() != 0) begin
            what = waiting_ui.pop_front();
            if (waiting.pop_front() < 3 * period) say("reset_short");
        end
    endfunction
    function void keep(input level, input [7:0] on_ui);
        begin
            free_pin = level;
            free_pin_at = pin_at;
            free_ui = on_ui;
            free_ui_at = ui_at;
            pin_early = 0;
            ui_early = 0;
            early.delete();
            freed = 0;
        end
    endfunction
    function void judge;
        begin
            while (waiting_ui.size() < waiting.size()) waiting_ui.push_back(ui_then);
            width();
            what = ui_then;
            if (reset_then === 1'b0) begin
                if (freed) keep(pin_then, ui_then);
                else if (first_due) begin
                    if (pin_moved) begin
                        pin_early = pin_early + 1;
                        early.push_back({1'b1, ui_then});
                    end
                    if (ui_moved) begin
                        ui_early = ui_early + 1;
                        early.push_back({1'b0, ui_then});
                    end
                end
                if (waiting_way) begin
                    later = 1;
                    way_in();
                    later = 0;
                end
                // What moved at the instant at which reset ended belongs to the end of reset, and has been put down there (I-148)
                if (instant != released) begin
                    if (pin_moved) begin
                        if (entering && instant < released + 4 * period) say("strobe_at_entry");
                        else if (slow) begin
                            if (ui_moved) say("byte_moved");                                        // the byte was not there before the change
                            if (instant < pin_last + 5 * period) say("changes_too_close");
                        end
                    end
                    if (ui_moved) begin
                        if (entering && instant < released + 4 * period) say("way_in_short");
                        else if (counted && instant < pin_last + 4 * period) say("byte_moved");
                    end
                    if (pin_moved && slow) counted = 1;
                end
            end
            freed = 0;
            waiting_way = 0;
            if (pin_moved) pin_last = instant;
            ui_moved = 0;
            pin_moved = 0;
        end
    endfunction
    // First in everything that the watcher does. If time has moved on, the instant before is over and gets its verdict. Then the three
    // wires are read as they are now, and what differs from the last look has changed at this instant. The watcher is woken by a change
    // of one of them and by every rising edge of the clock, and it looks at all three each time, for two reasons.
    //   The simulator runs the blocks of one instant in an order of its own. Reset can end just before an edge, and the block for the
    //   clock can still come before the one that waits for reset. With each wire read only in a block of its own, the watcher judged
    //   that edge with reset as it had been, and named a host that kept every rule. In the watcher since its first version, and found
    //   only when a bench without a pause between the two was tried, for the answer to the fifth review.
    //   A bench that gives an input its value where it declares it never changes it for anyone to see: in this simulator the value is
    //   on the wire before anything runs, and reset, worked out from such inputs, can be there as early. So the watcher takes its first
    //   look at time 0 by itself, and what a wire shows then it has had since the start.
    // To the watcher the chip is in reset whenever reset is not surely 0, as it is to the rules clock by clock
    function void seen;
        if ($time != instant) begin
            judge();
            reset_before = reset_then;
            instant = $time;
        end
        if (reset === 1'b0 && reset_then !== 1'b0) begin
            released = $time;
            waiting.push_back($time - began);
            freed = 1;
            first_due = 1;
        end
        if (reset !== 1'b0 && reset_then === 1'b0) began = $time;
        reset_then = reset;
        if (ui !== ui_then) begin
            ui_moved = 1;
            ui_at = $time;
            ui_then = ui;
        end
        if (pin !== pin_then) begin
            pin_moved = 1;
            pin_at = $time;
            pin_then = pin;
        end
    endfunction
    initial seen();
    always @(reset or ui or pin) seen();

    // ---------------------------------------------------------------- clock by clock
    function void way_in;
        begin
            if (free_ui != 8'h03 || free_ui_at + 2 * period > released) say("way_in_short");
            if (free_pin !== 1'b0 || free_pin_at + 2 * period > released) say("strobe_in_reset");
            // then each change after the end of reset and before the first clock, in order and with its own byte (I-141, I-149). Nothing is
            // said after these lines before `what` is set again, by the next clock or the next judge
            for (k = 0; k < ui_early + pin_early; k = k + 1) begin
                change = early[k];
                what = change[7:0];
                case (change[8])
                    1'b1: say("strobe_at_entry");
                    default: say("way_in_short");
                endcase
            end
        end
    endfunction
    reg was_reset = 0, was_clear = 0;                                       // nothing is "after reset" before a clock edge has seen one (I-114)
    reg safe_before = 0;                                                    // 00, 01 or 02 as a command on the last clock that saw reset
    reg was_first = 0;                                                      // the clock before this one was the first after reset
    integer g, n;
    always @(posedge clk) begin
        seen();
        what = ui;
        if (edged) begin
            // Asked wherever a time is judged. For reset: it was on at some time between the edge before and this one, the two edges
            // themselves left out. That is so if it was on just before now, or ended after the edge before (I-130)
            // and for the slow way in from this edge on, also when this edge is the first after reset and the one that sees 03 (I-147).
            // Reset has to be off for that: a 03 that waits on ui during a second reset asks for nothing yet, and the clock may have
            // changed between the two, while a fast host talked (I-177)
            if (timed && $time - edge_at != period && (reset_before !== 1'b0 || released > edge_at || entering || slow || (was_reset && reset === 1'b0 && ui == 8'h03))) say("clock_changed");
            period = $time - edge_at;
            timed = 1;
        end
        edge_at = $time;
        edged = 1;
        clock <= clock + 1;
        was_reset <= reset !== 1'b0;
        was_first <= was_reset && reset === 1'b0;
        was_clear <= reset === 1'b0 && command && code == 8'h01;
        if (reset !== 1'b0) begin
            entering = 0;
            counted = 0;
            safe_before = pin === 1'b0 && ui <= 8'h02;
            ui_before = ui;
        end else begin
            if (fresh && (is_data || (code != 8'h03 && code != 8'h00))) bytes <= bytes + 1;
            n = 0;
            for (g = 0; g < 3; g = g + 1) if (record[g]) n = n + 1;                 // all three groups can hand over a record on one clock
            records <= records + n;
            if (message && where[5:4] == 0 && where[3:0] < 3) words <= words + 1;
            if (message && where[5:4] == 1) shares <= shares + 1;
            if (`CHIP.reads) reads <= reads + 1;
            if (fresh && `CHIP.asks) asks <= asks + 1;

            // The way in. The instants of the last changes say whether 03 and the low uio[7] were there in time.
            if (was_reset && ui == 8'h03) begin
                entering = 1;
                // Reset ended at this very instant, and the simulator took that first. What the wires do at this instant still belongs to
                // the end of reset, whichever order the simulator takes it in, so the verdict waits until the instant is over (I-148)
                if (freed) begin
                    waiting_way = 1;
                    later_clock = clock;
                end else way_in();
            end
            first_due = 0;
            if (command && code == 8'h03 && !was_reset && !(was_first && entering)) say("slow_way_in");
            earlier = command && code <= 8'h02;                             // this clock's byte is allowed, so if the rule is broken, then by the byte before (I-133)
            if (was_reset && ui != 8'h03 && !(command && code <= 8'h02 && safe_before)) say("first_clock");
            earlier = 0;

            if (command && !known) say("command_unknown");
            if (command && code == 8'h10 && run) say("image_in_run");
            if (was_clear && fresh && (`CHIP.reads || `CHIP.asks)) say("read_after_clear");
            // While the chip runs no image is open (proved: `assert (!(run && image))` in evals/formal/claude/host.sv), so `run` says "a message"
            if (first_byte && run && ui[5:4] == 0) for (g = 0; g < 3; g = g + 1) if (ui[3:0] == g && waits[g]) say("no_room");
            if (|(record & kind_zero)) for (g = 0; g < 3; g = g + 1) if (record[g] && kind_zero[g]) say("kind_zero");
            if (first_byte && `CHIP.image && !(ui <= 8'h02 || ui == 8'h20)) say("tag");
            if (first_byte && run && !(ui <= 8'h02 || (ui >= 8'h10 && ui <= 8'h17))) say("tag");
            if (fresh && is_data && `CHIP.image && `CHIP.where == 6'h20 && `CHIP.header == 1 && ui != 8'h00) say("settings");
            if (fresh && is_data && `CHIP.image && `CHIP.where == 6'h20 && `CHIP.header == 2 && ui != 8'h01) say("settings");
        end
    end
    final begin
        seen();                                                             // the wires once more: a bench may change one and finish at that instant (I-150)
        judge();
        while (waiting.size() != 0) begin                                   // the run had no two clock edges at all
            void'(waiting.pop_front());
            what = waiting_ui.pop_front();
            say("reset_short");
        end
        $fdisplay(file, "watched %0d clocks, %0d bytes, %0d records, %0d words, %0d shares, %0d reads, %0d asks, %0d broken", clock, bytes, records, words, shares, reads, asks, broken);
    end
endmodule
`default_nettype wire
