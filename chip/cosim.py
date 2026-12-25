"""Run a program on the model of arch/lanes.py and on the Verilog, clock by clock, and compare everything a pin or the host can see.

    compare(program, pads, host)    pads: the seven levels on every clock. host: bytes the host sends, from traffic()
"""

import hashlib
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arch.lanes import Lanes
from chip.asm import image

TOOLS = ROOT / ".tools/oss-cad-suite/bin"
PINS = tuple(f"p{i}" for i in range(7))
RTL = [ROOT / "chip/rtl/tt_lanes.sv", ROOT / "chip/rtl/lane_group.sv"]
MEMORY = ROOT / "pulse/rtl/sram_256x32_sim.v"
BENCH = ROOT / "chip/tests/bench.sv"
RULES = ROOT / "chip/tests/rules.sv"
WATCH = os.environ.get("CHIP_RULES")                         # a folder. With it chip/tests/rules.sv watches the host in every run of the bench: chip/tests/rules_all.py
WATCHED = set()                                              # the benches that were built with the watcher, each by its where()
BUILT = {}                                                   # {bench: its number of groups}, for every bench that build() made in this process
ASIDE = {}                                                   # {where(bench): why it has no watcher}, said by the code that built it, and nobody else
SUMMARY = re.compile(r"watched \d+ clocks, \d+ bytes, \d+ records, \d+ words, \d+ shares, \d+ reads, \d+ asks, (\d+) broken")   # the watcher's last line
CHANGED = "not the chip's own Verilog, byte for byte: CHIP_RTL, or a chip changed on purpose for a control"


DRAIN = 120                                                  # enough for twelve records of seven bytes


def own(rtl):
    """Is this the chip's own Verilog? By what is in the files, not by their names: a copy counts, and a changed chip does not (I-122, I-123).
    Nor by their order, which means nothing to the compiler (I-135, found by Astra)"""
    return sorted(Path(file).read_bytes() for file in rtl) == sorted(Path(file).read_bytes() for file in RTL)


def build(groups=3, lanes=4, rtl=RTL, flags=()):
    watch = bool(WATCH) and groups == 3 and own(rtl)         # the watcher is written for the chip's three groups, and counts only for the chip's own Verilog
    if WATCH and not watch:
        why = f"a chip of {groups} groups, and the watcher is written for three" if groups != 3 else CHANGED
    if watch:
        rtl, flags = [*rtl, RULES], (*flags, "-s", "host_rules", "-DCHIP=bench.chip")
    sources = [BENCH, *rtl, MEMORY]
    key = hashlib.sha256(b"".join(Path(p).read_bytes() for p in sources) + repr((groups, lanes, flags)).encode()).hexdigest()[:16]
    folder = ROOT / "build/cosim"
    folder.mkdir(parents=True, exist_ok=True)
    # A bench that was built before is used again. Its name has the SHA-256 of what is in it, so a file that somebody has written over since is
    # not taken for it (I-193, found by Astra: a stock chip had been built in the place of a changed one, and was then set aside as that).
    # `key` is made of the files that are named here. A file that one of them takes in with `include is not looked at: if it changes, the bench
    # stays the old one (I-206, found by Astra). Nothing in chip/ has an `include
    exe = next((file for file in sorted(folder.glob(f"{key}.*.vvp")) if file.is_file() and file.name == f"{key}.{where(file)[:16]}.vvp"), None)
    if not exe:
        part = folder / f"{key}.{os.getpid()}"
        subprocess.run([TOOLS / "iverilog", "-g2012", "-s", "bench", *flags, f"-Pbench.GROUPS={groups}", f"-Pbench.LANES={lanes}", "-o", part, *map(str, sources)], check=True)
        exe = folder / f"{key}.{where(part)[:16]}.vvp"
        part.replace(exe)
    BUILT[exe] = groups
    put_down(exe, watch, why if WATCH and not watch else None)
    return exe


def where(exe):
    """The one name of a bench, whatever its file is called: the SHA-256 of what is in the file. I-136 and I-180, found by Astra: a str and a
    relative Path of one file were two benches here, and later two spellings of its name on a disk that takes capitals and small letters
    for the same, or two hard links. In each case a bench built anew under one name kept what had been said about the old one under the
    other, and a run of the stock chip was set aside as one of a changed chip. By its content a bench is the same under every name, and
    a file that anybody has written since, in whatever way, is not the bench that was put down"""
    return hashlib.sha256(Path(exe).read_bytes()).hexdigest()


def put_down(exe, watch, why):
    """What `note` will say about the runs of the bench that was just built here. If nobody asked for the watcher this time, then nothing is
    known about it, whatever was said about this bench or about another one in the same place before (I-136, found by Astra)"""
    exe = where(exe)
    WATCHED.discard(exe)
    ASIDE.pop(exe, None)
    if watch:
        WATCHED.add(exe)
    elif why:
        ASIDE[exe] = why


def bench(exe, top, source, rtl=RTL):
    """Builds a bench of its own, `source` with the top module `top` and a chip called `chip`, around this Verilog. While CHIP_RULES names a
    folder, the watcher stands next to the chip if the Verilog is the chip's own, and otherwise the bench is put down as one whose runs are
    not watched. Which of the two is decided here, by the files, and not by the test that asks (I-122, found by Astra)."""
    watch = bool(WATCH) and own(rtl)
    more, flags = ([RULES], ["-s", "host_rules", f"-DCHIP={top}.chip"]) if watch else ([], [])
    subprocess.run([TOOLS / "iverilog", "-g2012", "-s", top, *flags, "-o", exe, *map(str, [source, *rtl, *more, MEMORY])], check=True)
    put_down(exe, watch, CHANGED if WATCH else None)
    return exe


def model(program, pads, groups=3, lanes=4, idle=None, rng=None, pace=2, says=None, start=0, before=None, drain=0):
    """One line per clock in the bench's format, and the host's byte for every clock. The host reads a byte every `pace` clocks. With `rng` it also sends words and
    writes shared registers, and stops reading now and then. `says` holds messages of your own: {clock: (to a group?, number of the group or register, word)}.
    `start` is what the clock shows when the programs begin, a multiple of 4. `before` holds the seven levels from before the start, if they differ from the first of `pads`.
    With `drain` up to that many clocks follow, in which the pins keep their levels and the host finishes its message and reads until no record is waiting, and then once more. What the programs do in that time is in the trace, but not in the model's records,
    faults and marks."""
    m = Lanes(PINS, idle, groups=groups, most=lanes, together=True)
    m.before = before and dict(zip(PINS, before))
    m.load(program)
    m.manual = True
    m.clock = m.offset = start
    trace, host, message, after = [], [], [], None
    place = lambda n: m.contexts[n].group * lanes + m.contexts[n].index

    def clock(levels, read):
        """One clock: the next byte of a message, or a byte read, or nothing."""
        byte, done = None, False
        if message:
            host.append(message.pop(0))
            done = not message
        elif read:
            host.append(0x60)
            byte = m.read()
        else:
            host.append(0)
        if done and not after[0]:
            m.write(*after[1:])
        m.drive(dict(zip(PINS, levels)))
        m.step(1)
        if done and after[0]:
            m.give(*after[1:])
        trace.append(("".join(reversed(m.out)), {place(n) for _, n, _ in m.faults}, {place(c.number) for c in m.contexts if c.late}, m.full is not None, byte))

    for t, levels in enumerate(pads):
        if rng and not message and rng.random() < 0.02:
            word = rng.randrange(65536)
            empty = [g for g in range(len(program)) if not m.sent[g]]
            give = bool(rng.random() < 0.5 and empty)
            after = (give, rng.choice(empty) if give else rng.randrange(8), word)
            message = None
        if says and t in says:
            after, message = says[t], None
        if message is None:
            give, number, word = after
            message = [0x100 + number + (0 if give else 0x10), 0x100 | word & 255, 0x100 | word >> 8]
        clock(levels, t % pace == 0 and not (rng and t // 128 % 3 == 2))
    if not drain:
        return trace, host, m
    records, faults, full, late = list(m.records), len(m.faults), m.full, [c.late for c in m.contexts]
    for _ in range(drain - 1):
        if not any(m.queues) and not message:
            break
        clock(pads[-1], True)
    if message:
        raise RuntimeError("the host has not finished its message. DRAIN is too short")
    clock(pads[-1], True)                       # one more read finds a record that only the chip has
    unread = [r for r in records if r[4] is None]
    if unread:
        raise RuntimeError(f"the host has not read {unread[0]}. DRAIN is too short")
    m.records[:], m.full = records, full
    del m.faults[faults:]
    for c, mark in zip(m.contexts, late):
        c.late = mark
    return trace, host, m


def origin():
    """The test that asked for this run, as far as the call stack says: module and function. For the name of the watcher's file."""
    frame, name = sys._getframe(1), "unknown"
    while frame:
        stem = Path(frame.f_code.co_filename).stem
        if stem.startswith("test_"):
            name = f"{stem}.{frame.f_code.co_name}"
        frame = frame.f_back
    return name


RUNS = iter(range(10 ** 9))


def note(exe):
    """Before a run of `exe` while CHIP_RULES names a folder: a note there says whether this run is watched, and if not, why not. Gives
    the option for vvp and the report that has to be there afterwards (I-102, I-106). Why a bench is not watched is what `build` or `bench`
    found when they made it. A bench that nobody can vouch for stops the run: one that this process did not build with them (I-113)."""
    if not WATCH:
        return [], None
    name = f"{WATCH}/{origin()}.{os.getpid()}.{next(RUNS)}"
    bench = where(exe)
    if bench in WATCHED:
        Path(name + ".asked").touch()
        return [f"+rules={name}.txt"], Path(name + ".txt")
    if bench not in ASIDE:
        raise RuntimeError(f"{exe}: a bench that chip/cosim.py did not build while CHIP_RULES asked for the watcher, so nobody can say whether it has one")
    Path(name + ".unwatched").write_text(ASIDE[bench])
    return [], None


def parts(report):
    """(the lines of a report of the watcher, its last line), after checking that the report is
    whole. Every line is a rule, a clock and a byte. The last one is the summary with all eight of its numbers, and the number broken is
    the number of lines before it. I-158 and I-184, found by Astra: a report that was cut short, or that had other words in the middle of
    its summary, was read as a clean one"""
    *lines, last = Path(report).read_text().splitlines() or [""]
    summary = SUMMARY.fullmatch(last)
    if not summary or int(summary[1]) != len(lines) or not all(re.fullmatch(r"[a-z_0-9]+ \d+ [0-9a-fxzXZ]{2}", line) for line in lines):
        raise ValueError(f"{report}: not a whole report of the watcher")
    return lines, last


def whole(report):
    """After a run: the watcher's report has to be there, and whole"""
    if report:
        try:
            parts(report)
        except (OSError, ValueError) as problem:
            raise RuntimeError(f"the watcher left no whole report in {report}") from problem


def pad(level, enable):
    """Z if the driver is certainly off, the level if it is certainly on, and otherwise something that equals nothing (I-044, found by Codex Desktop)."""
    return "Z" if enable == "0" else level if enable == "1" and level in "01" else "?"


def rtl(exe, program, pads, host, idle=None, start=0, room=False, before=None):
    data = image(PINS, program, idle)
    if len(pads) > 65536 + DRAIN and not room:
        raise ValueError("the test bench holds 65,536 clocks. Use `start` to get near the end of the chip's clock, or build it with ROOM, at least DRAIN more than your clocks, and say `room`")
    number = lambda levels: f"{int(''.join(reversed(''.join(map(str, levels)))), 2):02x}"
    option, report = note(exe)
    with tempfile.TemporaryDirectory() as d:
        Path(d, "image.hex").write_text("\n".join(f"{b:02x}" for b in data))
        Path(d, "pads.hex").write_text("\n".join(map(number, pads)))
        Path(d, "host.hex").write_text("\n".join(f"{b:03x}" for b in host))
        subprocess.run([TOOLS / "vvp", "-n", exe, f"+size={len(data)}", f"+clocks={len(pads)}", f"+folder={d}", f"+start={start}"] + ([f"+before={number(before)}"] if before else [])
                       + option, check=True, stdout=subprocess.DEVNULL)
        whole(report)
        out = []
        for line in Path(d, "trace.txt").read_text().splitlines():
            w = line.split()
            bits = lambda h: {i for i in range(4 * len(h)) if int(h, 16) >> i & 1}
            read = int(w[5], 16) if host[len(out)] == 0x60 else None
            out.append(("".join(pad(v, e) for v, e in zip(w[0], w[1])), bits(w[2]), bits(w[3]), int(w[4], 16) != 0, read))
        return out


def compare(program, pads, groups=3, lanes=4, idle=None, rng=None, exe=None, says=None, start=0, pace=2, room=False, before=None):
    """Raises AssertionError at the first clock that differs. Returns the model, for looking at coverage."""
    if len(pads) > 65536 and not room:
        raise ValueError("the test bench holds 65,536 clocks. Use `start` to get near the end of the chip's clock, or build it with ROOM = clocks + DRAIN and say `room`")
    want, host, m = model(program, pads, groups, lanes, idle, rng, pace, says, start, before, DRAIN)
    pads = list(pads) + [pads[-1]] * (len(host) - len(pads))        # a record that nobody reads could be wrong, and nobody would know
    got = rtl(exe or build(groups, lanes), program, pads, host, idle, start, room, before)
    for clock, (w, g) in enumerate(zip(want, got)):
        if g != w:
            raise AssertionError(f"clock {clock}: pins, faults, late, lost, byte read: model {w}, chip {g}")
    if len(got) != len(want):
        raise AssertionError("the chip stopped early")
    return m


def rename(program, names):
    """The same program with the chip's own pin names, so that the first name becomes the first pin."""
    text = [p if isinstance(p, tuple) else (p,) for p in program]
    for i, name in enumerate(names):
        text = [(re.sub(rf"\b{name}\b(?!:)", PINS[i], t[0]), *t[1:]) for t in text]
    return [t if len(t) > 1 else t[0] for t in text]


def replay(case, program, exe=None):
    """Judge one case of evals/threeway on the model, then give the Verilog exactly the pin levels the model saw. Equal outputs on every clock mean an equal verdict."""
    from evals.threeway import capture, judge
    names, seen = tuple(case.wires), []

    class Recorder(Lanes):
        def drive(self, pins):
            seen.append([int(pins[p]) for p in names] + [1] * (len(PINS) - len(names)))
            super().drive(pins)

        def step(self, clocks):
            seen.extend([seen[-1]] * (clocks - 1))
            return super().step(clocks)

    m = Recorder(names, most=4, together=True)
    worst = judge(case, capture(case, m, program), m.host)
    room = len(seen) > 65536                    # UART at 9,600 baud: a byte takes 69,000 clocks of the 60 MHz harness, and four of them 157,000
    if room and exe is None:
        exe = build(flags=(f"-Pbench.ROOM={-(-len(seen) // 65536) * 65536 + DRAIN}",))
    compare(rename(program, names), seen, exe=exe, room=room)
    return worst
