"""Check the paths to synchronized samples before technology mapping."""
from collections import defaultdict
import subprocess

from experiments import registered_oe as oe
from v2.physical import TOP
from v2.boundary_bus import WORK


def inspect(module):
    sinks = defaultdict(list)
    for name, cell in module["cells"].items():
        for port, bits in cell["connections"].items():
            if cell["port_directions"][port] == "input":
                for i, bit in enumerate(bits):
                    sinks[bit].append((name, port, i))

    def nets(name):
        oe.require(name in module["netnames"], f"missing sampler net {name}")
        return module["netnames"][name]["bits"]

    def stage(d, q, exclusive=True):
        seen = 0
        for name, port, index in sinks[d]:
            cell = module["cells"][name]
            if (cell["type"] == "$dff" and port == "D" and
                    cell["connections"]["Q"][index] == q and
                    cell["connections"]["CLK"] == nets("clk") and
                    int(cell["parameters"]["CLK_POLARITY"], 2) == 1):
                seen += 1
        oe.require(seen == 1 and (not exclusive or len(sinks[d]) == 1),
                   f"unexpected sampler or raw fanout for bit {d}")
    for pin in range(8):
        first, second = ((nets("meta")[pin], nets("sensed")[pin]) if pin < 7 else
                         (nets("strobe_meta")[0], nets("strobe")[0]))
        # UIO7 is also the synchronous fast host's command/data selector.
        stage(module["ports"]["uio_in"]["bits"][pin], first, exclusive=pin != 7)
        stage(first, second)
        oe.require(sinks[second], "unused synchronizer")
    oe.require(not any("latch" in c["type"] for c in module["cells"].values()),
               "inferred latch in top-level control logic")
    return dict(protocol_chains=7, strobe_chains=1, stages=2,
                exceptions=["fast host data select", "bundled ui_in", "rst_n", "ena"])


def run(source, name):
    folder = WORK / name
    folder.mkdir(exist_ok=True, parents=True)
    (folder / "project.sv").write_text(source)
    script = ("read_verilog -sv project.sv; hierarchy -top tt_um_lanes; "
              "proc; opt_clean; write_json logic.json")
    with (folder / "yosys.log").open("w") as log:
        subprocess.run(["yosys", "-p", script], cwd=folder, check=True, timeout=90,
                       stdout=log, stderr=subprocess.STDOUT)
    module = oe.read(folder / "logic.json")["modules"][TOP]
    return inspect(module)
