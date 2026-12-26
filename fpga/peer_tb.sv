`timescale 1ns/1ps
module peer_tb;
    reg clk=0, reset_n=0, host_clk=0, mosi=0, cs_n=1;
    reg command_bit=0, peer_clk=1, selected=0;
    wire miso, reply, enable, ready, bad;
    always #20 clk = ~clk;
    ulx3s_top top(clk,reset_n,host_clk,mosi,cs_n,miso,command_bit,peer_clk,
                   selected,reply,enable,ready,bad);

    reg [7:0] result;
    task spi(input [15:0] word_in, input integer bits);
        integer k;
        begin
            if (miso!==1'bz) $fatal(1,"MISO driven before select");
            cs_n=0; #2000;
            for (k=bits-1;k>=0;k=k-1) begin
                mosi=word_in[k]; #1000;
                result={result[6:0],miso};
                host_clk=1; #1000; host_clk=0;
            end
            #2000; cs_n=1; #2000;
            if (miso!==1'bz) $fatal(1,"MISO driven after select");
        end
    endtask
    task status;
        begin
            spi('hf7,8); spi('hf7,8);
            if (result!==8'h03) $fatal(1,"status %h",result);
        end
    endtask

    integer frames=0;
    task peer(input [6:0] command, input [7:0] expected, input integer cut);
        integer k;
        reg [31:0] samples;
        begin
            if (enable!==0 || reply!==1'bz) $fatal(1,"idle owner");
            samples=0;
            selected=1;
            // 8 MHz PIO, 4 instructions' worth of time per half-cycle.
            for (k=0;k<15;k=k+1) begin
                if (k<7) command_bit=command[k];
                #500;
                if (k<7 && (enable!==0 || reply!==1'bz)) $fatal(1,"predrive");
                if (k>=7 && (enable!==1 || reply!==expected[k-7]))
                    $fatal(1,"frame %d bit %d, request %h, expected %h, OE %b, pin %b",
                           frames,k-7,command,expected,enable,reply);
                samples={samples[29:0],enable,reply===1'b1};
                peer_clk=0;
                if (cut && k==7) begin
                    #71; reset_n=0; #9;
                    if (enable!==0 || reply!==1'bz) $fatal(1,"reset during reply");
                    #420;
                end else #500;
                peer_clk=1;
                if (cut && k==7) k=15;
            end
            #500; selected=0; #1000;
            if (enable!==0 || reply!==1'bz) $fatal(1,"late release");
            if (!cut) begin
                $display("capture %08x %02x",{samples[29:0],2'b0},expected);
                frames=frames+1;
            end
        end
    endtask
    task boot;
        begin
            reset_n=0; #2300;
            if (enable!==0 || reply!==1'bz || ready!==0) $fatal(1,"unsafe reset");
            reset_n=1; #2400;
            if (ready!==1 || bad!==0) $fatal(1,"bridge start");
        end
    endtask
    integer file, rc, op, a, b, offset;
    initial begin
        if (!$value$plusargs("phase=%d",offset)) offset=3;
        #(offset);
        boot();
        file=$fopen("vectors","r");
        if (!file) $fatal(1,"vectors missing");
        while (!$feof(file)) begin
            rc=$fscanf(file,"%d %h %h\n",op,a,b);
            if (rc!=3) $fatal(1,"invalid vector");
            case (op)
                0: spi(a,8);
                1: status();
                2: begin peer(a,b,0); status(); end
                3: begin
                    // Neither a truncated frame nor excess clocks may clear a running image.
                    spi(1,7);
                    if (bad!==1) $fatal(1,"short frame accepted");
                    status();
                    spi('h181,9);
                    status();
                    peer(a,b,1);
                    boot();
                end
                default: $fatal(1,"bad operation");
            endcase
        end
        if (bad!==0 || !frames) $fatal(1,"no valid run");
        $display("PASS %0d",frames);
        $finish;
    end
endmodule
