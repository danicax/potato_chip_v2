"""Compare every terminal in two flat digital netlists after collapsing ECO buffers."""
from argparse import ArgumentParser
from collections import defaultdict, Counter
import json
from pathlib import Path
import re
import subprocess
import tempfile
from v2.physical import TOP, digest


def load(net):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path/"net.v").symlink_to(net.resolve(strict=True))
        subprocess.run(["yosys", "-Q", "-q", "-p", "read_verilog net.v; write_json net.json"],
                       check=True, cwd=path)
        modules = json.loads((path/"net.json").read_text())["modules"]
    if set(modules) != {TOP}:
        raise ValueError("expected a single flat top")
    return modules[TOP]


def signature(mod):
    parent = {}
    endpoints = defaultdict(list)
    extra = Counter()
    def root(bit):
        while bit in parent:
            bit = parent[bit]
        return bit
    def wire(bit, terminal):
        endpoints[root(bit)].append(terminal)
    for name, cell in mod["cells"].items():
        pins, kind = cell["connections"], cell["type"]
        if cell.get("parameters"):
            raise ValueError("unexpected cell parameters")
        if name.startswith("eco_"):
            if (kind not in {"sg13cmos5l_buf_4", "sg13cmos5l_buf_8", "sg13cmos5l_dlygate4sd3_1"}
                or set(pins) != {"A", "X"} or len(pins["A"]) != 1 or len(pins["X"]) != 1):
                raise ValueError("unexpected inserted logic")
            a, x = root(pins["A"][0]), root(pins["X"][0])
            if a == x or not isinstance(a,int) or not isinstance(x,int):
                raise ValueError("invalid buffer chain")
            parent[x] = a
            extra[kind] += 1
    for name, cell in mod["cells"].items():
        if name.startswith("eco_"):
            continue
        pins, kind = cell["connections"], cell["type"]
        if not pins:
            if not re.fullmatch(r"sg13cmos5l_(?:fill_[12]|decap_[48])",kind):
                raise ValueError("unknown unconnected cell")
            continue
        for pin, bits in pins.items():
            for i, bit in enumerate(bits):
                wire(bit,(kind, name, pin, i))
    for name, port in mod["ports"].items():
        for i, bit in enumerate(port["bits"]):
            wire(bit,("$top", name, port["direction"], i))
    return frozenset((str(k) if isinstance(k,str) else "", tuple(sorted(v))) for k,v in endpoints.items()), dict(extra)


def compare(before, after):
    original, old = signature(load(before))
    trial, added = signature(load(after))
    if old or not added or original != trial:
        raise ValueError(f"connectivity mismatch on {len(original ^ trial)} net signatures")
    return dict(original_sha256=digest(before), repaired_sha256=digest(after), checker_sha256=digest(Path(__file__)),
                nets=len(original), terminals=sum(len(x) for _,x in original), added=added,
                scope="Named functional terminals and top ports, treating inserted delay cells and buffers as wires")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("before", type=Path)
    cli.add_argument("after", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    res = compare(args.before, args.after)
    args.output.write_text(json.dumps(res,indent=2)+"\n")
    print(res)
