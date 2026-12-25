// Replays recorded inputs on a chip with thousands of planted bugs, of which `mutsel` switches one on. Prints for each bug the first run that notices it:
//   by a pin that is driven or not, by its level while it is driven, by a level that moves as the pin is let go, or by a byte that the host reads.
//   input file: per run "R <clocks> <name> <at> <start>" (if start is not 0, the chip's clock is set to it before word number `at`), then per clock a word in hex {back, look, rst_n, ena, uio[7:0], ui[7:0]}. look: the host reads uo on this clock. back: a pin that
//   the chip drives reads what it drives. "planted FILE healthy" prints for each run the bytes that the host reads from the chip without a bug
#ifdef COVER                                   // chip/quality/coverage.py: the unchanged chip, once through everything
#include "Vtt_um_lanes.h"
#include "Vtt_um_lanes___024root.h"
#include "verilated_cov.h"
typedef Vtt_um_lanes Chip;
#define CLOCK tt_um_lanes__DOT__clock
#else
#include "Vplanted.h"
#include "Vplanted___024root.h"
typedef Vplanted Chip;
#define CLOCK planted__DOT__clock_register
#endif
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>
struct Run { std::string name; int at, start; std::vector<unsigned> in, out; };
static Chip* chip;
static inline unsigned step(const Run& r, size_t i) {
    unsigned w = r.in[i];
    if (r.start && i == (size_t)r.at) chip->rootp->CLOCK = r.start;
    chip->ui_in = w & 255; chip->uio_in = w >> 8 & 255; chip->ena = w >> 16 & 1; chip->rst_n = w >> 17 & 1;
    chip->clk = 0; chip->eval();
    if (w >> 19 & 1) { unsigned on = chip->uio_oe & 127; chip->uio_in = (w >> 8 & 255 & ~on) | (chip->uio_out & on); chip->eval(); }
    unsigned seen = w >> 18 & 1 ? 0x100u | chip->uo_out : 0;            // before the edge, as a host sees it
    chip->clk = 1; chip->eval();
    unsigned oe = chip->uio_oe, level = chip->uio_out;
    static unsigned driven, before;                 // a level that moves on the very clock on which its pin is let go makes a false pulse
    unsigned dip = i ? driven & ~oe & (before ^ level) & 127 : 0;
    driven = oe; before = level;
    return seen | oe << 9 | (level & oe) << 17 | dip << 25;
}
int main(int argc, char** argv) {
    FILE* f = fopen(argv[1], "r"); int from = atoi(argv[2]), to = argc > 3 ? atoi(argv[3]) : 0;
    std::vector<Run> runs; int n, at, start; char name[256]; unsigned w;
    while (fscanf(f, " R %d %255s %d %d", &n, name, &at, &start) == 4) { Run r; r.name = name; r.at = at; r.start = start; r.in.reserve(n); for (int i = 0; i < n; i++) { if (fscanf(f, "%x", &w) != 1) return 2; r.in.push_back(w); } runs.push_back(r); }
    chip = new Chip;
#ifdef COVER
    for (auto& r : runs) for (size_t i = 0; i < r.in.size(); i++) step(r, i);
    VerilatedCov::write(argv[4]);
    return 0;
#else
    chip->mutsel = 0;
    for (auto& r : runs) for (size_t i = 0; i < r.in.size(); i++) r.out.push_back(step(r, i));
    if (std::string(argv[2]) == "healthy") {
        for (auto& r : runs) { printf("H"); for (unsigned o : r.out) if (o >> 8 & 1) printf(" %u", o & 255); printf("\n"); }
        return 0;
    }
    for (int m = from; m < to; m++) {
        chip->mutsel = m; const char* by = "-"; long at = 0;
        for (auto& r : runs) {
            for (size_t i = 0; i < r.in.size(); i++) if (step(r, i) != r.out[i]) { by = r.name.c_str(); at = i; break; }
            if (by[0] != '-') break;
        }
        printf("%d %s %ld\n", m, by, at); fflush(stdout);
    }
#endif
}
