"""Package only the routed checkpoint. A new physical winner needs its own hashes."""
from argparse import ArgumentParser
import gzip
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from experiments import registered_oe as oe
from physical import joint_final, oe_bundle
from v2.physical import ROOT, TOP, digest

STORE = ROOT / "release/checkpoint10"
FILES = {"gds": "gds/tt_um_lanes.gds", "lef": "lef/tt_um_lanes.lef", "nl": "nl/tt_um_lanes.nl.v"}


def verify():
    report = oe.read(ROOT / "evidence/joint-final.json")
    joint_final.validate(report)
    oe.require(report["route"]["variant"]["rtl_sha256"] == sha256(oe.design().encode()).hexdigest(),
               "release RTL differs from verified layout")
    return report["route"]["hashes"]


def pack(final, dest):
    hashes = verify()
    for key, filename in FILES.items():
        oe.require(digest(final / filename) == hashes[key], f"wrong {key} file")
    dest.mkdir(exist_ok=False, parents=True)
    for filename in FILES.values():
        path = final / filename
        (dest / (path.name + ".gz")).write_bytes(gzip.compress(path.read_bytes(), mtime=0))


def unpack(dest, store=STORE):
    hashes = verify()
    data = {}
    for key, filename in FILES.items():
        name = Path(filename).name
        data[name] = gzip.decompress((store / (name + ".gz")).read_bytes())
        oe.require(sha256(data[name]).hexdigest() == hashes[key], f"release digest mismatch for {name}")
    # No destination is created until all three files pass.
    if dest.exists():
        with TemporaryDirectory() as tmp:
            expected = Path(tmp) / "clean"
            unpack(expected, store)
            for entry in expected.rglob("*"):
                if entry.is_file():
                    key = entry.relative_to(expected)
                    oe.require(digest(entry) == digest(dest / key), f"stale release file {key}")
        return
    oe_bundle.bundle(dest)
    for name, content in data.items():
        (dest / name).write_bytes(content)
    (dest / "layout.sha256").write_text("".join(
        f"{hashes[k]}  {Path(v).name}\n" for k, v in FILES.items()))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--pack", type=Path, help="original post-fill final directory")
    cli.add_argument("--output", type=Path, default=ROOT / "build/checkpoint10")
    args = cli.parse_args()
    if args.pack:
        pack(args.pack, STORE)
    unpack(args.output)
    print(f"Verified GDS, LEF, gate netlist and registered source for {TOP}")
