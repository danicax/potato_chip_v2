`default_nettype none
// Loads an image, drives the seven pins and the host's byte from files and writes one line per clock: levels, enables, flags, and the byte on uo.
// Before the start the pins have the levels of +before, or else those of the first clock.
module bench;
    reg clk = 0, rst_n = 0, data = 0;
    reg [7:0] ui = 0, shown;
    reg [6:0] pads;
    wire [7:0] uo, uio_out, uio_oe;
    parameter GROUPS = 3, LANES = 4;
    parameter ROOM = 65536 + 120;       // clocks that fit: those of a test, and then DRAIN of chip/cosim.py, in which the host reads what is left
    tt_um_lanes #(.GROUPS(GROUPS), .LANES(LANES)) chip(.ui_in(ui), .uo_out(uo), .uio_in({data, pads}), .uio_out(uio_out), .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
    reg [7:0] image [0:8191];
    reg [6:0] levels [0:ROOM-1];
    reg [8:0] host [0:ROOM-1];
    integer size, clocks, i, f, start;
    reg [8*200:1] folder;
    task tick; begin #5 clk = 1; #5 clk = 0; end endtask
    wire [GROUPS*LANES-1:0] fault, late;
    wire [GROUPS-1:0] lost;
    for (genvar g = 0; g < GROUPS; g = g + 1) begin : taps
        assign fault[g*LANES +: LANES] = chip.groups[g].fault;
        assign late[g*LANES +: LANES] = chip.groups[g].late;
        assign lost[g] = chip.groups[g].lost;
    end
    initial begin
        if (!$value$plusargs("size=%d", size) || !$value$plusargs("clocks=%d", clocks) || !$value$plusargs("folder=%s", folder)) $fatal;
        $readmemh({folder, "/image.hex"}, image, 0, size-1);
        $readmemh({folder, "/pads.hex"}, levels, 0, clocks-1);
        $readmemh({folder, "/host.hex"}, host, 0, clocks-1);
        if (!$value$plusargs("before=%h", pads)) pads = levels[0];
        f = $fopen({folder, "/trace.txt"}, "w");
        repeat (3) tick;
        rst_n = 1; tick;
        ui = 8'h10; tick;
        data = 1;
        for (i = 0; i < size; i = i + 1) begin ui = image[i]; tick; end
        data = 0; ui = 0; repeat (3) tick;
        ui = 8'h02; tick;
        ui = 0;
        if ($value$plusargs("start=%d", start)) chip.clock = start[15:0];     // a multiple of 4, so that every lane keeps its turns
        for (i = 0; i < clocks; i = i + 1) begin
            pads = levels[i];
            {data, ui} = host[i];
            #1 shown = uo;                  // what the host sees on this clock, before the edge
            #4 clk = 1; #5 clk = 0;
            $fwrite(f, "%b %b %h %h %h %h\n", uio_out[6:0], uio_oe[6:0], fault, late, lost, shown);
        end
        $fclose(f);
        $finish;
    end
endmodule
`default_nettype wire
