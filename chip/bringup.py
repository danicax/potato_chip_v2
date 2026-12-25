"""The first programs for a chip that comes back from the factory: python3 chip/bringup.py [--save FILE] [--conversations FILE] [--board FILE]

They need a host and nothing else, not even pull-ups: every pin is driven from before the start, and the chip reads back its own pins. Each step loads an image, waits, reads the records and
compares them with the model's. The last record of every lane mixes all that the lane computed, so one wrong bit anywhere on the way shows. The same steps run on the Verilog
(chip/tests/test_bringup.py), and on the gates and the layout (T-023).

The last steps are conversations: after the start the host writes the shared registers and sends words, and the lanes tell what arrived. The first programs alone never
used that part of the chip (chip/quality/first_programs.py counts what they miss). When a word arrives depends on the host, and every record carries its clock, so
these steps say which bytes of the answer are clocks and do not count (`mask`), and the model's answer is taken only if it is the same for hosts of several speeds.

--save writes everything that a host needs for the programs as JSON: the bytes to send, in the form for a slow host, how many clocks to wait, and the bytes that
must come back. --conversations writes the same for the conversations, and with it `first`, the clocks to wait after the start, `say`, what to send then,
[[1, group, word] or [0, shared register, word], ...], each word only when the status of its group shows room, and `mask`, the bits of each byte that count.
A host runs the programs first and the conversations after them, in this order and without a reset in between: the last conversation looks for what the one
before it left behind."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arch.lanes import Lanes
from arch.machine import Fault
from chip import host
from chip.asm import image
from chip.board import clocks as mask_of

PINS = tuple(f"p{i}" for i in range(7))
IDLE = {p: str(i & 1) for i, p in enumerate(PINS)}


def memory(seed):
    """Three passes over all data words: write, check and write the opposite, check again. The pattern holds the address, so that a stuck address line shows.

    A store into one half of a memory word must leave the other half alone (the third pass, asked for by Codex Desktop). Whether a stray write shows depends on what was there: it shows in the
    second half of a word if the two halves agree, and in the first half if they are opposites. So they agree in every other word and are opposites in the rest, up to the two address bits."""
    return f"""
fill:   call pattern 00000000
        st A B 0
        add B 1
        if B < 256 fill
        mov B 0
check:  call pattern 00000000
        ld S B 0
        if A != S wrong
        set S 65535
        xor A S
        st A B 0
        ld S B 0
        if A != S wrong
        add B 1
        if B < 256 check
        mov B 0
again:  call pattern 00000000
        set S 65535
        xor A S
        ld S B 0
        if A != S wrong
        add B 1
        if B < 256 again
        host mask B S
        goto end
wrong:  host error B S
        goto end
pattern: mov A B
        shl A 8
        or A B
        set S {seed}
        xor A S
        if B & 1 second
        ret 0
second: if B & 2 other
        ret 0
other:  set S 65535
        xor A S
        ret 0
end:
"""


def mixed(rng, size):
    """Any instruction in any order, but only jumps ahead and only waits that end, so that every lane arrives at its last record."""
    reg = lambda: rng.choice("ABS")
    pin = lambda: rng.choice(PINS)
    bit = lambda: rng.choice("01")
    number = lambda: rng.choice((1, 3, 255, 4095, rng.randrange(4096), rng.randrange(4096)))
    x = lambda: rng.choice(("A", "B", "S", number()))
    extra = lambda: f" @{rng.choice((2, 3, 7, 31, 64))}" if rng.random() < 0.1 else ""
    count = [0]

    def label():
        count[0] += 1
        return f"l{count[0]}"

    def plain():
        return rng.choice((
            lambda: f"{rng.choice(('add', 'sub', 'and', 'or', 'xor', 'mov', 'shl', 'shr', 'mask'))} {reg()} {x()}", lambda: f"{rng.choice(('add', 'sub', 'xor'))} {reg()} {reg()}",
            lambda: f"set {reg()} {rng.randrange(65536)}", lambda: f"{rng.choice(('now', 'when'))} {reg()}", lambda: f"edge {reg()} {pin()}",
            lambda: f"{rng.choice(('get', 'put', 'post'))} {reg()} {rng.randrange(8)}", lambda: f"{rng.choice(('ld', 'st'))} {reg()} {rng.choice('ABS0')} {rng.randrange(256)}",
            lambda: f"drive {pin()} {bit()}", lambda: f"shift {pin()}", lambda: f"{rng.choice(('sample', 'in'))} {pin()}", lambda: f"load8 {rng.randrange(256):08b}"))() + extra()

    def block():
        kind, l, r, p, near = rng.randrange(11), label(), reg(), pin(), rng.randrange(2, 60)
        other = rng.choice([q for q in "ABS" if q != r])
        return ([f"if {r} {rng.choice(('==', '!=', '<', '>=', '&'))} {x()} {l}", plain(), f"{l}:"], [f"branch {bit()} {l}", plain(), plain(), f"{l}:"], [f"goto {l}", plain(), f"{l}:"],
                [f"call {l} {rng.randrange(256):08b}", plain(), f"goto {l}x", f"{l}: shift {p}", f"sample {pin()}", f"ret {bit()}", plain(), f"ret {bit()}", f"{l}x:"],
                [f"now {r}", f"add {r} {near}", f"waitt {p} {bit()} {r} {l}", f"when {other}", f"{l}:"], [f"drive {p} {'1'}", f"now {r}", f"add {r} 40", f"waitt {p} 1 {r} {l}", f"{l}:"],
                [f"now {r}", f"add {r} {near}", f"until {r}"], [f"now {r}", f"add {r} {near}", f"samplet {p} {r}", f"branch {bit()} {l}", plain(), f"{l}:"],
                [f"now {r}", f"add {r} {near}", f"drivet {p} {bit()} {r}"], [f"sleep {rng.randrange(1, 90)}"],
                [f"loop {3 if size < 60 else 4} {rng.choice((2, 3, 9))}", plain(), plain(), plain()] + ([plain()] if size >= 60 else []))[kind]

    out = []
    while len([line for line in out if not line.endswith(":")]) < size:
        out += block() if rng.random() < 0.45 else [plain()]
    return "\n".join(out + ["xor A B", "host mask A S"])


def waits(rng, turn):
    """The waits without a time limit: one lane moves the pins, the others wait for them. Four turns use every pin."""
    moves = "\n".join(f"drive {p} {v} @{rng.randrange(20, 50)}" for _ in range(3) for p in rng.sample(PINS, 7) for v in "01")
    for_pins = "\n".join(f"wait {p} {rng.choice('01')}\nwhen S\nxor A S\nsample {p}\nchange {p}\nwhen S\nadd A S\nsamplet {rng.choice(PINS)} A 1" if i % 3 else f"wait {p} 0\nwait {p} 1\nin {p}\nxor A S" for i, p in enumerate(PINS[(2 * turn + i) % 7] for i in range(4)))
    return [moves + "\nloop 2 200\ndrive p0 0 @9\ndrive p0 1 @9", (for_pins + "\nhost mask A S", 4), (for_pins + "\nhost stop A B", 2)]


def expect(program, clocks=20000):
    """(clocks until every lane has stopped, bytes that the host then reads, status of the groups), from the model. None if it does not end, or ends badly. None also if the answer depends on the
    levels of the pins before the start: the chip does not drive them yet, so they float, and nobody knows what they show (I-055)."""
    answers = [play(program, clocks, {p: str(v >> i & 1) for i, p in enumerate(PINS)}) for v in (127, 0, 0b0110100, 0b1001011)]
    return answers[0] if all(a == answers[0] for a in answers) else None


def play(program, clocks, before):
    m = Lanes(PINS, IDLE, most=4, together=True)
    m.before = before
    out = m.load(program)
    m.manual = True
    for t in range(clocks):
        m.drive(dict(out))
        out = dict(m.step(1))
        if "Z" in out.values():
            return None
        if all(c.pc >= len(c.code) and not c.waiting and not c.delay for c in m.contexts) and t > 20:
            break
    else:
        return None
    if m.faults or m.full is not None:
        return None
    late = [any(c.late for c in m.contexts if c.group == g) for g in range(3)]
    stream = []
    while True:
        if m.reading is None and not any(m.queues):
            break
        stream.append(m.read())
        m.drive(dict(out))
        m.step(1)
    return t + 8, stream + [0], [late[g] << 3 | 2 for g in range(3)]


def steps(count=24, seed=7):
    """[{name, program, wait, answer, status}]"""
    rng = random.Random(seed)
    out = []

    def add(name, program):
        e = expect(program)
        if e:
            out.append(dict(name=name, program=program, wait=e[0], answer=e[1], status=e[2]))
        return bool(e)

    for s in (0x0000, 0xFFFF, 0x5AA5):
        if not add(f"memory {s:04x}", [memory(s ^ g * 0x1111) for g in range(3)]) or any(r[0] != 7 for r in host.records(out[-1]["answer"])):
            raise Fault("the memory test does not end, or finds an error where there is none")
    made = 0
    while made < 4:
        made += add(f"waits {made}", waits(rng, made))
    made = 0
    while made < count:
        lanes = [rng.choice((1, 2, 4, 4)) for _ in range(3)]
        data = [{a: rng.randrange(65536) for a in range(256)} for _ in range(3)]
        # every third one fills the program memory to the top, so that every word of it is fetched
        size = [246, 230, 238] if made % 3 == 0 else [rng.randrange(40, 118) for _ in range(3)]
        program = [(mixed(rng, n), k, d) for n, k, d in zip(size, lanes, data)]
        if made % 3 == 0:
            program = [("\n".join("add A 1" if line.startswith(("ld ", "st ")) else line for line in t.split("\n")), k) for t, k, _ in program]
        try:
            made += add(f"mixed {made}", program)
        except Fault:
            pass                                # too long after all
    return out


def talk(step):
    """The bytes for a slow host that load and start this step."""
    return host.slow(host.load(image(PINS, step["program"], IDLE)))


def told(g, words):
    """Says what it finds in a shared register before the host can have written it, rolls `words` words from the host into one, then says three pairs of shared
    registers: four records, as many as can wait for the host. Each word changes the result, and with the words of the seed that the file uses, 11,
    so does swapping any two of the words a group gets. Other words need not have that: with seed 767 two words of group 1 can trade places and
    give the same sum (I-171, found by Astra).
    Not every order does: the result is a 16-bit sum, and in `words 1` five other orders of a group's words, the last word kept, give the same answer
    (I-166, found by Astra). The shared register looked at before the host writes is 7 minus the group, so only registers 5, 6 and 7 are seen to
    start at 0 (I-162, found by Astra); the host then writes all eight, and those eight are read back."""
    return f"""
        get S {7 - g}
        host start S
        loop 6 {words}
        take A
        mov S B
        shl B 1
        shr S 15
        or B S
        xor B A
        host byte B A
        get A {g}
        get S {g + 3}
        host mask A S
        get A 6
        get S 7
        host stop A S
"""


def talks(seed=11):
    """[{name, program, first, say, wait, answer, mask, status}]. Three conversations: all words and shared registers. Then one that leaves things behind for the
    next start to clear: a word that no lane takes, a lane that waits for a word that never comes, values in every shared register. Then the first kind once more
    with other numbers, where a word left over from before, or a value left in shared register 5, 6 or 7, would change the answer. A value left in registers
    0 to 4 would not: they are written before they are read (I-162)."""
    rng, out = random.Random(seed), []
    word = lambda: rng.randrange(1, 65536)

    def full(name, words):
        say = [(0, r, word()) for r in rng.sample(range(8), 8)]
        say += [(1, g, word()) for _ in range(words) for g in rng.sample(range(3), 3)]
        return name, [told(g, words) for g in range(3)], say

    left = ["sleep 30\nhost byte 1", "take A\nhost byte A\ntake B\nhost stop B", "take A\nget B 2\nhost byte A B"]
    for name, program, say in (full("words 0", 6), ("left over", left, [(0, r, word()) for r in range(8)] + [(1, g, word()) for g in (2, 1, 0)]), full("words 1", 9)):
        runs = [converse(program, say, gap, {p: str(v >> i & 1) for i, p in enumerate(PINS)}) for gap in (3, 16, 61) for v in (127, 0)]
        if None in runs or any(masked(r) != masked(runs[0]) for r in runs):
            raise Fault(f"{name}: the answer depends on when the host speaks")
        assert mask_of(bytes(runs[0][1])) == bytes(runs[0][2]), name      # the board works the mask out from the answer, and it must agree (I-159)
        out.append(dict(name=name, program=program, first=FIRST, say=[list(s) for s in say], wait=max(r[0] for r in runs), answer=runs[0][1], mask=runs[0][2], status=runs[0][3]))
    if out[1]["status"] != [0, 3, 2]:
        raise Fault("the conversation that leaves things behind must end with a word that nobody took and a lane that waits")
    return out


FIRST = 16      # clocks between the start and the host's first message, so that a lane can look at a shared register before the host writes it


def masked(run):
    return [byte & mask for byte, mask in zip(run[1], run[2])], run[3]


def converse(program, say, gap, before, clocks=4000):
    """(clocks to wait after the last message, bytes that the host then reads, which of them count, status of the groups), from the model, for a host that waits
    `gap` clocks between its messages and never sends a word without room for it. None if a lane does something illegal or a record is lost."""
    m = Lanes(PINS, IDLE, most=4, together=True)
    m.before = before
    out = [m.load(program)]
    m.manual = True

    def clock():
        m.drive(dict(out[0]))
        out[0] = dict(m.step(1))

    for _ in range(FIRST):
        clock()
    for to_group, number, value in say:
        for _ in range(gap):
            clock()
        if to_group:
            for _ in range(clocks):
                if not m.sent[number]:
                    break
                clock()
            else:
                return None                     # no room for this word, ever
            clock()
            m.give(number, value)
        else:
            m.write(number, value)
            clock()
    waits = lambda c: c.pc < len(c.code) and c.code[c.pc][0] == "take" and not m.sent[c.group] and not c.delay
    for t in range(clocks):
        if all(waits(c) or c.pc >= len(c.code) and not c.waiting and not c.delay for c in m.contexts):
            break
        clock()
    else:
        return None
    if m.faults or m.full is not None or "Z" in out[0].values():
        return None
    status = [any(c.pc < len(c.code) for c in m.contexts if c.group == g) | (not m.sent[g]) << 1 | any(c.late for c in m.contexts if c.group == g) << 3 for g in range(3)]
    stream, mask = [], []
    while m.reading is not None or any(m.queues):
        first = m.reading is None
        stream.append(m.read())
        if first:
            size = 7 if stream[-1] & 0x80 else 5
            mask += [255, 0, 0] + [255] * (size - 3)        # the header, the two bytes of the clock, the values
        clock()
    return t + 64, stream + [0], mask + [255], status


def signed(lines):
    """The file for chip/board.py from its steps, one line of JSON each. The first line says how many there are and gives the SHA-256 of all that follows,
    so that the board refuses a file in which a step changed since. I-172 and I-173, found by Astra: with one digit changed, a register that
    does not exist or a tag that means nothing went to the chip, and since the chip looks at fewer bits every step still passed."""
    text = "".join(line + "\n" for line in lines)
    return json.dumps(dict(steps=len(lines), sha256=sha256(text.encode()).hexdigest())) + "\n" + text


def board(all_):
    """The steps as chip/board.py wants them, each short, since the board has little memory. The numbers show if a line is missing or comes twice."""
    more = lambda s: dict(first=s["first"], say=s["say"], mask=bytes(s["mask"]).hex()) if "say" in s else {}
    return signed([json.dumps(dict(number=n, name=s["name"], image=bytes(image(PINS, s["program"], IDLE)).hex(), wait=s["wait"], answer=bytes(s["answer"]).hex(), status=bytes(s["status"]).hex(), **more(s))) for n, s in enumerate(all_, 1)])


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--save", type=Path)
    a.add_argument("--conversations", type=Path, help="the steps in which the host goes on talking after the start, in the form of --save with `first`, `say` and `mask`")
    a.add_argument("--board", type=Path, help="one line for each step, for chip/board.py on Tiny Tapeout's demo board: the programs, then the conversations")
    a = a.parse_args()
    programs, conversations = steps(), talks()
    for s in programs + conversations:
        print(f"{s['name']:14} {s['wait']:6} clocks, {len(host.records(s['answer'])):2} records" + (f", {len(s['say'])} messages from the host after the start" if "say" in s else ""))
    saved = lambda s: dict(name=s["name"], send=talk(s), wait=s["wait"], answer=s["answer"], status=s["status"])
    if a.save:                                  # the programs alone, as this file always was: others replay it as it is (review/equality/COLD.md)
        a.save.write_text(json.dumps([saved(s) for s in programs]) + "\n")
    if a.conversations:
        a.conversations.write_text(json.dumps([dict(saved(s), first=s["first"], say=s["say"], mask=s["mask"]) for s in conversations]) + "\n")
    if a.board:
        a.board.write_text(board(programs + conversations))


if __name__ == "__main__":
    main()
