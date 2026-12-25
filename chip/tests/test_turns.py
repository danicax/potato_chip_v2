"""Each group counts turns by itself, so that no signal has to cross the chip for it. This proves, for every state that the chip can reach after a reset and not only for some programs, that
the three registers equal what they stand for: the low bits of the clock. Groups have 1, 2 or 4 lanes. An image that asks for 3 is not allowed, and is left out here. The proof is by induction over one clock, with Yosys. What the memories
return may be anything at any time."""

from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / ".tools/oss-cad-suite/bin"
LANE, TOP = ((ROOT / "chip/rtl" / name).read_text() for name in ("lane_group.sv", "tt_lanes.sv"))

EQUAL = """
    wire [LW-1:0] turn_now = clock[LW-1:0] & turns[LW-1:0], turn_next = (clock[LW-1:0] + 1'b1) & turns[LW-1:0];      // from the setting itself, not from mask_ (found by Codex Desktop)
    always @* assert (mask_ == turns);
    wire [LANES-1:0] turn_hot = 1 << turn_now;
    always @* if (was_reset && run && turns != 2) begin
        assert (cur == turn_now);
        assert (nxt == turn_next);
        assert (here == turn_hot);
    end
"""
STEP = """
    always @(posedge clk) was_reset <= was_reset || reset;
    always @* if (was_reset) assert (!(image && run));         // a step on the way: settings cannot change while lanes run
"""


def put(text, *pairs):
    for old, new in pairs:
        assert text.count(old) >= 1, old
        text = text.replace(old, new, 1)
    return text


def proves(lane=LANE, top=TOP):
    """The assertions stand inside the modules, because Yosys does not follow a name into another module and makes an empty wire of it instead."""
    lane = put(lane, ("input wire clk, run,", "input wire was_reset, clk, run,"), ("endmodule", EQUAL + "endmodule"))
    top = put(top, ("localparam integer PINS = 7;", "localparam integer PINS = 7;\n    reg was_reset = 0;        // nothing is known before the first reset"),
              ("            .clk(clk), .run(", "            .was_reset(was_reset), .clk(clk), .run("), ("endmodule", STEP + "endmodule"))
    with tempfile.TemporaryDirectory() as d:
        Path(d, "lane.sv").write_text(lane)
        Path(d, "top.sv").write_text(top)
        out = subprocess.run([TOOLS / "yosys", "-p", f"read_verilog -formal -sv {d}/lane.sv {d}/top.sv; read_verilog -lib {ROOT / 'chip/rtl/macro.sv'}; hierarchy -top tt_um_lanes; proc; flatten; "
                              "delete t:RM_IHPSG13*; setundef -undriven -anyseq; opt_clean; memory_map; opt; async2sync; dffunmap; chformal -lower; opt_clean; sat -tempinduct -prove-asserts -maxsteps 3 -seq 1 tt_um_lanes"],
                             capture_output=True, text=True)
    text = out.stdout + out.stderr
    if "implicitly declared" in text or text.count("Import proof for assert") < 10:
        raise RuntimeError("the proof does not see what it is about")
    if "Induction step proven: SUCCESS!" in text:
        return True
    if "model found for base case: FAIL!" in text or "Reached maximum number of time steps -> proof failed." in text:
        return False
    raise RuntimeError(text[-1500:])


class Turns(unittest.TestCase):
    def test_the_counters_equal_the_clock(self):
        self.assertTrue(proves())

    def test_the_proof_can_fail(self):
        for old, new in (("cur <= run ? nxt", "cur <= run ? nxt + 1'b1"), ("(nxt + 1'b1) & mask_", "(nxt + 1'b1)  | mask_"), (": l == 0;", ": l == 1;"), (": first;", ": {LW{1'b0}};"),
                         ("LANES == 1 ? 2'd0 : turns;", "LANES == 1 ? 2'd0 : 2'd0;"), ("LANES == 1 ? 2'd0 : turns;", "LANES == 1 ? 2'd0 : turns & 2'd1;"), ("LANES == 1 ? 2'd0 : turns;", "LANES == 1 ? 2'd0 : 2'd3;")):
            with self.subTest(new):
                self.assertEqual(LANE.count(old), 1)
                self.assertFalse(proves(LANE.replace(old, new)))


if __name__ == "__main__":
    unittest.main()
