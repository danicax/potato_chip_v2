// Drive during the low phase and sample settled outputs just before each edge.
module queue_tb;
    reg clk = 0;
    reg run, rx, take, tx, grant;
    reg [7:0] din, result;
    wire valid, send, overflow;
    wire [7:0] word, dout;
    bridge dut (.*);

    integer fd;
    initial begin
        fd = $fopen("vectors.txt", "r");
        if (!fd) $fatal(1, "cannot open vectors.txt");
        while ($fscanf(fd, "%d %d %h %d %d %h %d", run, rx, din, take, tx, result, grant) == 7) begin
            #4;
            $display("%b %02h %b %02h %b", valid, word, send, dout, overflow);
            clk = 1;
            #4 clk = 0;
            #2;
        end
        $fclose(fd);
        $finish(0);
    end
endmodule
