// One external host transfer. Sample the host byte before the edge and return
// the registered pin drivers just after it, before the peer chooses its inputs.
#include "Vtt_um_lanes.h"
extern "C" unsigned tick(unsigned ui, unsigned pins, unsigned ctl) {
    static Vtt_um_lanes chip;
    chip.clk = 0;
    chip.rst_n = ctl & 1;
    chip.ena = ctl >> 1;
    chip.ui_in = ui;
    chip.uio_in = pins;
    chip.eval();
    const unsigned read = chip.uo_out;
    chip.clk = 1;
    chip.eval();
    return (read << 16) | (chip.uio_oe << 8) | chip.uio_out;
}
