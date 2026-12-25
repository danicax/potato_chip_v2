"""Replay closed-loop 48 MHz reference traces on the real image loader.

The binary format is eight unsigned bytes per rising edge. The peer drives
ui, uio and rst_n once. It may sample the host byte before the edge and
checks output enable, driven pins and diagnostics after the edge. No other
host or backdoor memory access is available.
"""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from struct import Struct
import subprocess

from arch.lanes import Lanes, PACE
from chip import cosim
from chip.asm import image
from evals.lab.contract import HZ, Trace

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "build/qualify"
SRAM = ROOT / "pulse/rtl/sram_256x32_sim.v"
PACK = Struct("8B").pack


def encode(stimulus, program):
    if stimulus["hz"] != HZ:
        raise ValueError("wrong clock")
    names = stimulus["pins"]
    pads, events = 127, defaultdict(list)
    for i, pin in enumerate(names):
        for t, v in stimulus["inputs"][pin]:
            events[t].append((pin, v))
            if t == 0 and v == "0":
                pads &= ~(1 << i)
    data = image(cosim.PINS, cosim.rename(program, names))
    # Reset, idle, begin image, bytes on the shared port, settle, start.
    buf = bytearray(PACK(0, pads, 0, 0, 0, 0, 0, 0) * 3)
    for b in [0, 0x10, *(0x100 | b for b in data), 0, 0, 0, 2]:
        buf += PACK(b & 255, pads | ((b >> 8) << 7), 1, 0, 0, 0, 0, 0)
    m = Lanes(names, most=4, together=True)
    out = m.load(program)
    m.manual = True
    changes = {pin: [] for pin in names}
    prev = dict.fromkeys(names, "Z")
    peer = prev.copy()
    reads = 0

    def step(read):
        nonlocal reads, out
        host = m.read() if read else 0
        reads += read
        m.drive(levels)
        out = m.step(1)
        oe = drive = 0
        for i, pin in enumerate(names):
            if out[pin] != "Z":
                oe |= 1 << i
                drive |= int(out[pin]) << i
        flags = (bool(m.faults) << 2) | (any(c.late for c in m.contexts) << 1) | (m.full is not None)
        buf.extend(PACK(0x60 if read else 0, pads, 1, read, host, oe, drive, flags))

    for t in range(stimulus["clocks"]):
        levels, pads = {}, 127
        for pin, v in events.get(t, ()):
            peer[pin] = v
        for i, pin in enumerate(names):
            if out[pin] != prev[pin]:
                changes[pin].append((t, out[pin]))
            low = "0" in (peer[pin], out[pin])
            levels[pin] = "0" if low else "1"
            if low:
                pads &= ~(1 << i)
        prev = out
        step(t % PACE == 0)
    trace = Trace(stimulus["clocks"], changes, list(m.host), any(c.late for c in m.contexts),
                  m.full is not None, bool(m.faults))
    for _ in range(cosim.DRAIN - 1):
        if not any(m.queues):
            break
        step(True)
    if any(m.queues):
        raise ValueError("host drain incomplete")
    step(True)
    return trace, buf, reads, len(data)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def sources(reference=False):
    rtl = ROOT / ("chip/rtl" if reference else "v2/rtl")
    names = ["tt_lanes.sv", "lane_group.sv"]
    if not reference:
        names.append("reaction.sv")
    return [rtl / x for x in names] + [SRAM]


TOP = """
module qualification #(parameter integer GROUPS=3) (
    input wire clk, rst_n, input wire [7:0] ui, uio,
    output wire [7:0] host, driven, oe, output wire [2:0] diag
);
    tt_um_lanes #(.GROUPS(GROUPS), .LANES(4)) chip(
        .clk(clk), .rst_n(rst_n), .ena(1'b1), .ui_in(ui), .uio_in(uio),
        .uo_out(host), .uio_out(driven), .uio_oe(oe));
    wire [GROUPS-1:0] fault, late, lost;
    for (genvar g=0; g<GROUPS; g=g+1) begin
        assign fault[g] = |chip.groups[g].fault;
        assign late[g] = |chip.groups[g].late;
        assign lost[g] = chip.groups[g].lost;
    end
    assign diag = {|fault, |late, |lost};
endmodule
"""

DRIVER = r"""
#include "Vqualification.h"
#include <cstdint>
#include <iostream>
#include <string>
int main() {
    Vqualification chip;
    uint8_t b[8];
    size_t n = 0, reads = 0;
    while (std::cin.read(reinterpret_cast<char*>(b), sizeof b)) {
        chip.clk = 0; chip.ui = b[0]; chip.uio = b[1]; chip.rst_n = b[2]; chip.eval();
        uint8_t host = chip.host;
        chip.clk = 1; chip.eval();
        const char *error = nullptr;
        if (b[3] && host != b[4]) error = "host";
        else if (chip.oe != b[5]) error = "enable";
        else if ((chip.driven & chip.oe) != b[6]) error = "drive";
        else if (b[2] && chip.diag != b[7]) error = "flags";
        if (error) {
            std::cout << error << " " << n << std::endl;
            return 3;
        }
        reads += b[3];
        ++n;
    }
    if (!std::cin.eof() || std::cin.gcount() || !n) return 2;
    chip.final();
    std::cout << "ok " << n << " " << reads << std::endl;
}
"""


def compile_rtl(groups, reference=False):
    folder = WORK / (("reference" if reference else "integrated") + str(groups))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "top.sv").write_text(TOP)
    (folder / "check.cpp").write_text(DRIVER)
    cmd = ["verilator", "--cc", "--exe", "--build", "-j", "2", "-Wno-fatal",
           "--top-module", "qualification", f"-GGROUPS={groups}", "top.sv",
           *map(str, sources(reference)), "check.cpp"]
    log = folder / "build.log"
    with log.open("w") as stdout:
        result = subprocess.run(cmd, cwd=folder, stdout=stdout, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"{log}\n{log.read_text()[-1800:]}")
    return folder / "obj_dir/Vqualification"
