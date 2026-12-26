"""Check a single freshly collected checkpoint 10 build against published evidence."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

from experiments import registered_oe as oe
from physical import joint_final, joint_grid, joint_repeat, joint_review, oe_rebuild, rebuild
from physical.loads import require
from v2.physical import ROOT, digest


def design_files(final, report, published):
    for key, path in oe_rebuild.EXACT.items():
        require(digest(final/path) == published["exact"][key], "changed final file " + path)
    raw = oe_rebuild.hashes(report)
    for key, path in rebuild.DATED.items():
        data = (final/path).read_bytes()
        require(sha256(data).hexdigest() == raw[key], "report from another run " + path)
        require(rebuild.canonical(data, key) == published["dated"][key]["common"],
                "change beyond date in " + path)


def parent_grid(parent, grid):
    """The parent SPEF date changes in a new build. Verify its contents first."""
    history = oe.read(joint_repeat.PARENT)
    stress = oe.read(joint_review.BASE)["stress"]
    reference = oe.read(ROOT/"evidence/joint-grid-09.json")
    joint_grid.validate(reference, stress)
    spef = parent/"finish/runs/wokwi/final"/rebuild.DATED["spef"]
    require(digest(parent/"rerouted.odb") == history["edited_database"] and
            rebuild.canonical(spef.read_bytes(), "spef") == history["dated"]["spef"]["common"],
            "different parent route or extracted wiring")
    stress["inputs"]["SPEF"] = reference["inputs"]["SPEF"] = digest(spef)
    require(joint_grid.collect(grid, stress) == reference, "changed checkpoint 09 grid")


def check(root, report):
    published = oe.read(ROOT/"evidence/joint-repeat.json")
    joint_repeat.validate(published)
    joint_final.validate(report)
    edit = root/"edit"
    require(digest(edit/"rerouted.odb") == published["database"]
            and digest(edit/"edit.log") == report["edit_log"], "different layout input")
    final = oe_rebuild.raw(edit/"finish", report)
    design_files(final, report, published)
    require(oe_rebuild.fingerprint(joint_repeat.measurements(report)) == published["results"],
            "timing or behavioral measurements changed")
    return published["contents"]


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("report", type=Path)
    cli.add_argument("--grid09", nargs=2, type=Path, metavar=("PARENT", "GRID"))
    args = cli.parse_args()
    result = check(args.root, oe.read(args.report))
    if args.grid09:
        parent_grid(*args.grid09)
    print("Matched checkpoint 10 design and measurements", result)
