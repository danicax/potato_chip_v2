"""Run python3 -m unittest arch.latency.test_firmware with Icarus on PATH.

Clocks below are measured between the lane group's TAKE and PUT 7 edges.
This test bypasses the host loader, queues and serial pins.
"""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from arch.latency.firmware import NAMES, data, expected, program
from chip.asm import Lanes, encode, fits

ROOT = Path(__file__).resolve().parents[2]
# Alternate writes and reads, then visit every byte three times. This also
# wraps the 16-bit accumulator. The last write and the final sum are nonzero.
COMMANDS = [3, 255, 0, 127, 128, 1, 165, 7] + [(i * 133 + 31) & 255 for i in range(768)]
BENCH = r"""
module bench;
    parameter COUNT = 1;
    reg clk = 0, run = 0, valid = 0, loading = 1;
    reg [1:0] turns;
    reg [15:0] cycle;
    reg [7:0] commands [0:COUNT-1], x;
    reg [31:0] image [0:255];
    wire [7:0] addr;
    wire [31:0] word;
    wire take, put, store, post, record;
    wire [1:0] lane;
    wire [2:0] index;
    wire [15:0] value;
    wire [3:0] fault, late;
    integer i, pass, n, accepted, replied, due, start, last_bg [0:3];

    lane_group dut(.clk(clk), .run(run), .turns(turns), .clock(cycle),
        .sensed(7'b0), .moved(7'b0), .edges(112'b0), .shared(128'b0),
        .addr(addr), .word(word), .store(store), .sent_valid(valid),
        .sent_word({8'd0, x}), .sent_take(take), .record_lane(lane),
        .share_put(put), .share_index(index), .share_value(value),
        .fault(fault), .late(late), .share_post(post), .record(record));
    lane_memory mem(.clk(clk), .write(loading), .addr(loading ? i[7:0] : addr),
        .in(image[i[7:0]]), .mask(32'hffffffff), .out(word));

    task tick; begin #5 clk = 1; #5 clk = 0; end endtask
    initial begin
        if (!$value$plusargs("turns=%d", turns)) $fatal;
        $readmemh("image.hex", image);
        $readmemh("commands.hex", commands);
        for (i = 0; i < 256; i = i + 1) tick;
        loading = 0;
        for (pass = 0; pass < 2; pass = pass + 1) begin
            run = 0; valid = 0; tick;
            n = pass ? 8 : COUNT;
            accepted = 0; replied = 0; due = 0;
            for (i = 0; i < 4; i = i + 1) last_bg[i] = -1;
            run = 1;
            for (cycle = 0; cycle < 40*n + 64; cycle = cycle + 1) begin
                valid = accepted < n && cycle >= due;
                x = valid ? commands[accepted] : 8'hxx;
                #1;
                if ({fault,late,store,post,record} !== 0) $fatal(1, "fault or side effect");
                if (take) begin
                    if (!valid || lane !== 0 || accepted != replied) $fatal(1, "bad TAKE");
                    start = cycle;
                    accepted = accepted + 1;
                    // Include both a continuously waiting byte and idle gaps.
                    due = cycle + (accepted % 5 == 0 ? 30 + accepted % 4 : 1);
                end
                if (put) begin
                    if (index === 7 && lane === 0 && accepted == replied + 1) begin
                        $display("reply %0d %0d", value[7:0], cycle-start);
                        replied = replied + 1;
                        if (replied == n) due = cycle + 32;
                    end else if (index === 6 && lane > 0 && lane <= turns && value === {14'd0,lane}) begin
                        if (last_bg[lane] >= 0 && cycle-last_bg[lane] != 2*(turns+1))
                            $fatal(1, "background stalled");
                        last_bg[lane] = cycle;
                    end else $fatal(1, "bad PUT");
                end
                tick;
                if (replied == n && cycle >= due) break;
            end
            if (replied != n) $fatal(1, "missing reply");
            for (i = 1; i <= turns; i = i + 1)
                if (cycle-last_bg[i] > 2*(turns+1)) $fatal(1, "missing background lane");
        end
        $finish;
    end
endmodule
"""


class Firmware(unittest.TestCase):
    def test_known_answers(self):
        vectors = {
            "echo": [3, 255, 0, 127, 128, 1, 165, 7],
            "xor": [166, 90, 165, 218, 37, 164, 0, 162],
            "state": [3, 2, 2, 129, 1, 2, 167, 174],
            "register": [3, 127, 127, 254, 0, 1, 37, 44],
            "lookup": [4, 112, 41, 112, 41, 114, 150, 40],
        }
        self.assertEqual(data("lookup"), {j: (73 * j + 41) % 256 for j in range(16)})
        for name in NAMES:
            self.assertEqual(expected(name, COMMANDS[:8]), vectors[name], name)

    def test_rtl(self):
        build = ROOT / "build/latency"
        build.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build, prefix="firmware-") as tmp:
            path = Path(tmp)
            (path / "bench.sv").write_text(BENCH)
            (path / "commands.hex").write_text("".join(f"{x:02x}\n" for x in COMMANDS))
            subprocess.run(["iverilog", "-g2012", "-s", "bench", f"-Pbench.COUNT={len(COMMANDS)}",
                            "-o", "bench.vvp", "bench.sv", ROOT / "chip/rtl/lane_group.sv",
                            ROOT / "chip/rtl/tt_lanes.sv", ROOT / "pulse/rtl/sram_256x32_sim.v"],
                           cwd=path, env=dict(os.environ, TMPDIR=tmp), check=True)
            for name in NAMES:
                code = Lanes([], most=4).assemble(program(name))
                memory = data(name)
                fits(code, memory)
                words = [0] * 256
                words[:len(code)] = [encode(*line) for line in code]
                for j, x in memory.items():
                    words[255 - j // 2] |= x << (16 * (j % 2))
                (path / "image.hex").write_text("".join(f"{w:08x}\n" for w in words))
                want = expected(name, COMMANDS) + expected(name, COMMANDS[:8])
                for k in (1, 2, 4):
                    with self.subTest(name=name, lanes=k):
                        sim = subprocess.run(["vvp", "bench.vvp", f"+turns={k-1}"], cwd=path,
                                             capture_output=True, text=True, timeout=30)
                        self.assertEqual(sim.returncode, 0, sim.stdout[-500:] + sim.stderr)
                        pairs = [tuple(map(int, line.split()[1:])) for line in sim.stdout.splitlines()
                                 if line.startswith("reply ")]
                        delay = {"echo": k, "xor": 2*k, "state": 2*k, "register": 3*k,
                                 "lookup": 5 if k == 1 else 4*k}[name]
                        self.assertEqual(pairs, [(y, delay) for y in want])


if __name__ == "__main__":
    unittest.main()
