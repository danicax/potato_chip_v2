"""How good are our tests? A tool plants bugs in the Verilog, one gate input or output at a time, and we replay the inputs of every test against each.

    python3 chip/quality/planted.py [--count 1000] [--seed 1]

Every run starts from what the tests send to the pins, and compares only what a pin or the host can show. The unchanged chip gives the expected outputs, and the tests themselves have
compared those with the model. A bug that nothing notices is either a hole in the tests or cannot be seen from outside. Those are listed, for a person to look at."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from chip import cosim
from chip.asm import image
from chip.cosim import MEMORY, PINS, RTL, TOOLS

SETUP = f"read_verilog -sv {RTL[0]} {RTL[1]}; read_verilog -lib {ROOT / 'chip/rtl/macro.sv'}; hierarchy -top tt_um_lanes; proc; opt -purge; memory_map; opt -purge; "
FLAT = "flatten; opt -purge; "
BACK, LOOK, RST, ENA = 1 << 19, 1 << 18, 1 << 17, 1 << 16


def word(ui, uio, rst=1, ena=1):
    data = uio >> 7
    return (LOOK if not data and (ui == 0x60 or ui >> 3 == 0b01110) else 0) | rst << 17 | ena << 16 | uio << 8 | ui


def record(stats=None):
    """Run the tests that talk to the pins, and keep everything that they send and every byte that the host got. BACK: a pin that the chip drives reads what it drives (I-049).
    Only runs on the chip as it is count: a test may also build one with other sizes, or a broken one."""
    from chip.tests import test_bringup, test_corners, test_cosim, test_examples, test_loader, test_wild
    runs, label = [], [""]
    real, whole = cosim.rtl, cosim.build()

    def rtl(exe, program, pads, host, idle=None, start=0, room=False, before=None):
        u = sum(v << i for i, v in enumerate(before or pads[0]))
        inputs = [word(0, u, rst=0)] * 3 + [word(0, u), word(0x10, u)] + [word(b, 0x80 | u) for b in image(PINS, program, idle)] + [word(0, u)] * 3 + [word(2, u)]
        begin = len(inputs)                     # here the bench sets the clock, so that a test can begin near its wrap
        inputs += [word(h & 255, h >> 8 << 7 | sum(v << i for i, v in enumerate(p))) for h, p in zip(host, pads)]
        out = real(exe, program, pads, host, idle, start, room, before)
        if exe != whole:
            return out
        runs.append((label[0], inputs, begin, start, [o[4] for o in out if o[4] is not None]))
        return out

    def loader(self, host):
        out = play_loader(self, host)
        runs.append((label[0], [word(0, 0x7f, rst=0)] * 3 + [word(h & 255, h >> 8 << 7 | 0x7f) for h in host], 0, 0, out[1]))
        return out

    def wild(self, b, taps=0, back=0):
        level, inputs, t, at = [0] * 18, [], test_wild.PERIOD // 2, 0
        events = sorted(b.events, key=lambda e: e[0])
        looks = [e[0] for e in events if e[1] == 20]
        while t < b.now + 20 * test_wild.PERIOD:
            while at < len(events) and events[at][0] < t:
                if events[at][1] < 18:
                    level[events[at][1]] = events[at][2]
                at += 1
            look = looks and looks[0] < t
            while looks and looks[0] < t:
                looks.pop(0)
            ui, uio = (sum(level[o + i] << i for i in range(8)) for o in (0, 8))
            inputs.append((BACK if back else 0) | (LOOK if look else 0) | level[16] << 17 | level[17] << 16 | uio << 8 | ui)
            t += test_wild.PERIOD
        out = play_wild(self, b, taps, back)
        if self.exe != type(self).exe:
            return out
        runs.append((label[0], inputs, 0, 0, out[0]))
        return out

    class Names(unittest.TextTestResult):
        def startTest(self, test):
            label[0] = test.id().split(".")[-1]
            super().startTest(test)

    play_loader, play_wild = test_loader.Loader.play, test_wild.Wild.play
    cosim.rtl, test_loader.Loader.play, test_wild.Wild.play = rtl, loader, wild
    try:
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromModule(m) for m in (test_examples, test_corners, test_cosim, test_loader, test_wild, test_bringup))
        result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=Names).run(suite)
    finally:
        cosim.rtl, test_loader.Loader.play, test_wild.Wild.play = real, play_loader, play_wild
    if not result.wasSuccessful():
        raise SystemExit("the tests fail on the unchanged chip")
    return runs


def recorded(folder, reuse=False):
    """The file with everything that the tests send."""
    inputs = folder / "inputs.txt"
    if not (reuse and inputs.exists()):
        print("recording what the tests send", flush=True)
        runs = record()
        random.Random(0).shuffle(runs)
        runs.sort(key=lambda r: len(r[1]) > 6000)       # short ones first, because the first that notices ends the search
        inputs.write_text("".join(f"R {len(i)} {n} {begin} {start}\n" + "\n".join(f"{w:x}" for w in i) + "\n" for n, i, begin, start, _ in runs))
        (folder / "answers.json").write_text(json.dumps([r[4] for r in runs]))
        print(f"{len(runs)} runs, {sum(len(r[1]) for r in runs):,} clocks", flush=True)
    return inputs


def build(folder, count, seed, factory):
    """One chip with `count` planted bugs. Returns the program and what each bug is. A bug in the design is in all three groups. A fault from the factory (`factory`) is in one."""
    ys = SETUP + (FLAT if factory else "")
    listed = folder / "list.txt"
    subprocess.run([TOOLS / "yosys", "-q", "-p", ys + f"mutate -list {count} -seed {seed} -none -o {listed}"], check=True, stderr=subprocess.DEVNULL)
    # a bug that depends on a second signal (cnot) can close a loop of gates that never settles, so only fixed and inverted signals are used
    bugs = [line for line in listed.read_text().splitlines() if line.strip() and "-mode cnot" not in line and not (factory and "-mode inv" in line)]
    bits = len(bugs).bit_length()
    (folder / "clock.vlt").write_text('`verilator_config\npublic_flat_rw -module "planted" -var "clock_register"\n')
    script = folder / "plant.ys"
    script.write_text(ys.replace("; ", "\n") + "\n" + "\n".join(b.replace("mutate ", f"mutate -ctrl mutsel {bits} {i} ", 1) for i, b in enumerate(bugs)) +
                      # a selector with two choices active gives both at once, as the gates do. Written as Verilog it would take the first one, and hide the bug
                      f"\nflatten\ntechmap t:$pmux\nrename tt_um_lanes planted\nwrite_verilog -noattr {folder / 'planted.v'}\n")
    subprocess.run([TOOLS / "yosys", "-q", script], check=True, stderr=subprocess.DEVNULL)
    # A bug behind a bit of the clock makes `clock` a wire, and the register gets a number for a name. The replay must set the register, or a test that begins near the wrap never gets there
    text = (folder / "planted.v").read_text()
    register = re.search(r"assign \{ [^}]*\bclock\[15\][^}]* \} = (_\d+_);|assign \{ (?=[^}]*\bclock\[)[^}]* \} = (_\d+_);", text)
    name = next(filter(None, register.groups())) if register else "clock"
    if not re.search(rf"reg \[15:0\] {name};", text):
        raise SystemExit(f"cannot find the register of the clock: {name}")
    (folder / "planted.v").write_text(re.sub(rf"(?<![\w\\.]){name}(?![\w])", "clock_register", text))
    subprocess.run([TOOLS / "verilator", "--cc", "--exe", "--build", "-O3", "-Wno-fatal", "-Wno-lint", "-Wno-style", "--no-timing", "--no-assert", "--top-module", "planted", folder / "clock.vlt", "--Mdir", folder / "obj",
                    folder / "planted.v", MEMORY, ROOT / "chip/quality/harness.cpp", "-CFLAGS", "-O2", "-o", "planted"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return folder / "obj/planted", bugs


def faithful(exe, inputs, answers):
    """The chip without a bug must give the host, in the replay, the same bytes as it gave in the test itself. Otherwise the replay is not what the test does."""
    said = [list(map(int, line.split()[1:])) for line in subprocess.run([exe, inputs, "healthy"], check=True, capture_output=True, text=True).stdout.splitlines()]
    told = json.loads(answers.read_text())
    names = re.findall(r"^R \d+ (\S+)", inputs.read_text(), flags=re.M)
    wrong = [n for n, s, t in zip(names, said, told) if s != t]
    if len(said) != len(told) or wrong:
        raise SystemExit(f"the replay of the healthy chip differs from the tests in {len(wrong)} of {len(told)} runs: {sorted(set(wrong))[:5]}")
    print(f"the healthy chip gives the same {sum(map(len, told)):,} bytes in the replay as in the tests", flush=True)


def cut(path, out):
    """Turn every register and memory into ports, so that only the gates between them are left: what they see becomes an output, what they give an input."""
    design = json.loads(path.read_text())
    m = design["modules"]["tt_um_lanes"]
    for name in sorted(m["cells"]):
        c = m["cells"][name]
        if c["type"] != "$dff" and c["type"].startswith("$"):
            continue
        for port, bits in sorted(c["connections"].items()):
            inward = c["port_directions"][port] == "output"
            m["ports"][f"{name}.{port}"] = dict(direction="input" if inward else "output", bits=bits)
            m["netnames"][f"{name}.{port}"] = dict(hide_name=0, bits=bits, attributes={})
        del m["cells"][name]
    out.write_text(json.dumps(design))


def gates(folder, tag, plant=""):
    """The chip between its registers as an AIGER file, with or without a bug."""
    whole, parts, out = (folder / f"{tag}.{end}" for end in ("json", "cut.json", "aig"))
    for script in (f"read_rtlil {folder / 'base.il'}\n{plant}\nflatten\ndffunmap\nwrite_json {whole}\n",
                   f"read_json {parts}\nsetundef -zero\ntechmap\nopt -full\naigmap\nopt_clean\nwrite_aiger -symbols {out}\n"):
        file = folder / f"{tag}.ys"
        file.write_text(script)
        subprocess.run([TOOLS / "yosys", "-q", file], check=True, stderr=subprocess.DEVNULL)
        if whole.exists():
            cut(whole, parts)
            whole.unlink()
    parts.unlink()
    file.unlink()
    return out


def harmless(folder, bug, number):
    """True if this bug cannot change any pin, memory input or next state of a register, whatever the state before: a proof over one clock, with ABC."""
    out = gates(folder, f"bug{number}", bug)
    text = subprocess.run([TOOLS / "yosys-abc", "-c", f"cec -n {folder / 'same.aig'} {out}"], capture_output=True, text=True).stdout
    out.unlink()
    if "Networks are equivalent" in text:
        return True
    if "NOT EQUIVALENT" in text:
        return False
    raise SystemExit(f"no verdict on {bug}: {text[-300:]}")


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--count", type=int, default=1000)
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    a.add_argument("--factory", action="store_true", help="faults of one copy: a wire stuck at 0 or 1 in one place, and only the bring-up programs may notice")
    a.add_argument("--reuse", action="store_true", help="use the inputs recorded last time")
    a.add_argument("--only", type=lambda t: [int(n) for n in t.split(",")], help="numbers of the bugs to plant, out of those that the same --count and --seed give: 8,49,59")
    a = a.parse_args()
    folder = ROOT / "build/planted"
    folder.mkdir(parents=True, exist_ok=True)
    inputs = recorded(folder, a.reuse)
    exe, bugs = build(folder, a.count, a.seed, a.factory)
    faithful(exe, inputs, folder / "answers.json")
    if a.factory:
        kept = [part for part in re.split(r"(?=^R )", inputs.read_text(), flags=re.M) if " test_every_step " in part.split("\n", 1)[0]]
        inputs = folder / "bringup.txt"
        inputs.write_text("".join(kept))
        print(f"{len(kept)} bring-up runs", flush=True)
    size = 1 if a.only else -(-len(bugs) // (a.jobs * 4))
    with ThreadPoolExecutor(a.jobs) as pool:
        parts = pool.map(lambda n: subprocess.run([exe, inputs, str(n), str(min(n + size, len(bugs)))], check=True, capture_output=True, text=True).stdout, a.only or range(1, len(bugs), size))
        found = {int(w[0]): (w[1], int(w[2])) for p in parts for w in map(str.split, p.splitlines())}
    missed = [n for n, (by, _) in found.items() if by == "-"]
    by = {}
    for name, _ in found.values():
        by[name] = by.get(name, 0) + 1
    print(f"{len(found) - len(missed)} of {len(found)} planted bugs noticed")
    for name, n in sorted(by.items(), key=lambda x: -x[1]):
        print(f"{n:6}  {'NOT NOTICED' if name == '-' else 'first by ' + name}")
    subprocess.run([TOOLS / "yosys", "-q", "-p", f"{SETUP}{FLAT if a.factory else ''} write_rtlil {folder / 'base.il'}"], check=True, stderr=subprocess.DEVNULL)
    gates(folder, "same")
    with ThreadPoolExecutor(a.jobs) as pool:
        cannot = dict(zip(missed, pool.map(lambda n: harmless(folder, bugs[n], n), missed)))
    print(f"{sum(cannot.values())} of the {len(missed)} others are proved to change nothing, and {len(missed) - sum(cannot.values())} need a look:")
    for n in missed:
        if not cannot[n]:
            what = dict(re.findall(r"-(mode|cell|port|portbit|src|wire|wirebit) (\S+)", bugs[n].replace(str(ROOT) + "/", "")))
            where = re.findall(r"-src \S*?(\w+\.sv:\d+)", bugs[n])
            print(f"    {n}: {what.get('mode')} on {what.get('port')}[{what.get('portbit')}] of {what.get('cell', '')[-60:]} {what.get('wire', '')} {' '.join(dict.fromkeys(where))}")


if __name__ == "__main__":
    main()
