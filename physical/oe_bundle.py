"""Bundle the same G3 registered I/O RTL exercised by the application and pin tests."""
from argparse import ArgumentParser
from pathlib import Path

from experiments import registered_oe as oe
from v2 import physical as phy


def bundle(dest):
    evidence = oe.read(phy.ROOT / "evidence/registered-oe.json")
    oe.validate(evidence)
    phy.bundle(dest, "extended", 3)
    rtl = dest / "src/project.sv"
    rtl.write_text(oe.design())
    oe.require(phy.digest(rtl) == evidence["rtl_sha256"], "unqualified RTL in package")
    oe.save(dest / "variant.json", dict(name=oe.NAME, groups=3, rtl_sha256=phy.digest(rtl)))
    manifest = dest / "source.sha256"
    files = sorted(p for p in dest.rglob("*") if p.is_file() and p != manifest)
    manifest.write_text("".join(f"{phy.digest(p)}  {p.relative_to(dest)}\n" for p in files))
    return phy.digest(manifest)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    dest = parser.parse_args().destination
    print(bundle(dest), dest)
