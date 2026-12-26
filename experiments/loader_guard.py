"""Candidate CRC-16 loader for registered G3. Does not modify the routed source."""
from binascii import crc_hqx
from hashlib import sha256
import shutil
import subprocess

from experiments import registered_oe as oe
from formal import integrated
from v2 import physical
from v2.physical import ROOT, once

WORK = ROOT / "build/loader-guard"
GUARD = ROOT / "experiments/loader_guard.svh"
PROPERTIES = ROOT / "formal/loader_guard.svh"


def design():
    original = "    wire starting = start && !run && image && configured && |loaded && header == 0 && part == 0 && profile_ok;"
    rtl = once(oe.design(), original, GUARD.read_text())
    return once(rtl, "status = ui_in[2:0] == 7 ? {bad_config ||",
                "status = ui_in[2:0] == 7 ? {rejected_start || bad_config ||")


def prefix(image):
    crc = crc_hqx(image, 0xffff)
    return [0x40 | (crc >> n & 15) for n in (12, 8, 4, 0)]


def load(image):
    """Pairs of data flag and byte. chip.host.slow converts these for a strobe host."""
    return [(False, 1), (False, 16), *((False, x) for x in prefix(image)),
            *((True, x) for x in image), (False, 2)]


def proof():
    rtl = integrated.inject(design())
    harness = integrated.HARNESS.read_text()
    rtl = once(rtl, harness, harness + PROPERTIES.read_text())
    script = once(integrated.SETUP, "6 t:$assert", "10 t:$assert")
    for mutant in (True, False):
        folder = WORK / ("fault" if mutant else "clean")
        folder.mkdir(parents=True, exist_ok=True)
        source = once(rtl, "wire crc_ready = has_payload", "wire crc_ready = 1'b1 || has_payload") if mutant else rtl
        (folder / "design.sv").write_text(source)
        with (folder / "proof.log").open("w") as log:
            subprocess.run(["yosys", "-Q", "-T", "-p", script + (integrated.BREAK if mutant else integrated.PROVE)],
                           cwd=folder, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=300)
        result = (folder / "proof.log").read_text()
        marker = "SAT proof finished - model found: FAIL!" if mutant else "Induction step proven: SUCCESS!"
        oe.require(marker in result, "unexpected loader proof result")
    return dict(assertions=10, induction=True, bypass_rejected=True, scope=integrated.SCOPE)


def map_area():
    # Map both under the same library, ABC script and tool versions.
    areas = {}
    for name, src in (("reference", oe.design()), ("guard", design())):
        folder = WORK / ("map-" + name)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "project.sv").write_text(src)
        shutil.copyfile(physical.LIB, folder / "cells.lib")
        (folder / "abc.constr").write_text("set_driving_cell sg13cmos5l_buf_1\nset_load 10\n")
        with (folder / "map.log").open("w") as log:
            subprocess.run(["yosys", "-p", physical.SCRIPT], cwd=folder, stdout=log,
                           stderr=subprocess.STDOUT, check=True, timeout=300)
        areas[name] = physical.area(oe.read(folder / "stats.json")["design"], 3)
    areas["library_sha256"] = physical.digest(physical.LIB)
    areas["guard_sha256"] = sha256(design().encode()).hexdigest()
    areas["reference_sha256"] = sha256(oe.design().encode()).hexdigest()
    oe.save(WORK / "area.json", areas)
    return areas


if __name__ == "__main__":
    print(proof(), flush=True)
    print(map_area())
