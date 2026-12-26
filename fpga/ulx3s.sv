`default_nettype none
// ULX3S bench fixture. The chip still loads through its normal slow host.
// SPI mode 0, exactly eight bits per select. Output is the previous host read.
module ulx3s_top(
    input wire clk_25mhz, reset_n,
    input wire host_clk, host_mosi, host_cs_n,
    output wire host_miso,
    input wire command_bit, peer_clk, peer_select,
    inout wire reply,
    output wire reply_oe, bridge_ready, bad_frame
);
    // Hold the chip in reset through startup. Enter slow mode with UI=03,
    // strobe low. Do not accept an SPI frame until we have seen CS idle.
    reg [15:0] startup = 0;
    always @(posedge clk_25mhz or negedge reset_n)
        if (!reset_n) startup <= 0;
        else startup <= {startup[14:0],1'b1};
    wire live = startup[15];
    reg [2:0] meta, sampled, prior;
    always @(posedge clk_25mhz) begin
        meta <= {host_cs_n,host_clk,host_mosi};
        sampled <= meta;
        prior <= sampled;
    end
    wire cs_n = sampled[2], sck = sampled[1], mosi = sampled[0];
    reg armed, active, fault, issue, strobe;
    reg [3:0] count;
    reg [7:0] rx, tx, ui;
    wire [7:0] shown, data, oe;
    assign bridge_ready = live && armed;
    assign bad_frame = live && fault;
    assign host_miso = live && active && !host_cs_n ? tx[7] : 1'bz;
    always @(posedge clk_25mhz) begin
        if (!live) begin
            ui <= 8'h03;
            strobe <= 0;
            issue <= 0;
            armed <= 0;
            active <= 0;
            fault <= 0;
            count <= 0;
            rx <= 0;
            tx <= 0;
        end else begin
            issue <= 0;
            if (issue) strobe <= !strobe;
            if (cs_n && !sck) armed <= 1;
            if (cs_n) begin
                if (active) begin
                    if (count==8 && !sck) begin
                        ui <= rx;
                        issue <= 1;
                    end else fault <= 1;
                end
                active <= 0;
            end else if (prior[2] && armed) begin
                active <= 1;
                tx <= shown;
                count <= sck ? 9 : 0;
            end else if (active) begin
                if (sck && !prior[1]) begin
                    rx <= {rx[6:0],mosi};
                    if (count < 9) count <= count+1'b1;
                end
                if (!sck && prior[1]) tx <= {tx[6:0],1'b0};
            end
        end
    end

    // Only UIO5 has a physical driver. Never pass an image's other enables
    // through to the controller outputs. UIO0/1 are held at idle J.
    wire [7:0] pins = {strobe,1'b0,reply,peer_select,peer_clk,command_bit,2'b01};
    assign reply_oe = live && oe[5];
    assign reply = reply_oe ? data[5] : 1'bz;
    tt_um_lanes dut(.clk(clk_25mhz),.rst_n(startup[7]),.ena(1'b1),
        .ui_in(ui),.uo_out(shown),.uio_in(pins),.uio_out(data),.uio_oe(oe));
endmodule
`default_nettype wire
