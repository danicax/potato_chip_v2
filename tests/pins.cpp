// Only the eight host pins and bidirectional pads are visible to this driver.
// Log the value BEFORE the active edge, exactly as an external peer samples it.
#include "Vtt_um_lanes.h"
#include "verilated.h"
#include <cstdio>
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    Vtt_um_lanes dut;
    unsigned char input[3], output[3];
    while (fread(input, 1, 3, stdin) == 3) {
        dut.ui_in = input[0]; dut.uio_in = input[1];
        dut.rst_n = input[2]&1; dut.ena = (input[2]>>1)&1;
        dut.clk = 0; dut.eval();
        output[0] = dut.uio_out; output[1] = dut.uio_oe; output[2] = dut.uo_out;
        if (fwrite(output, 1, 3, stdout) != 3) return 2;
        dut.clk = 1; dut.eval();
    }
    dut.final();
    return ferror(stdin) || ferror(stdout);
}
