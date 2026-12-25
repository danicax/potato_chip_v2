"""Runs the chip on Tiny Tapeout's demo board. This file runs on the board itself, in MicroPython.

On a computer:      python3 chip/bringup.py --board checks.jsonl        and copy board.py and checks.jsonl to the board
On the board:       all switches for the inputs off, then
                    import board
                    chip = board.find()
                    chip.check("checks.jsonl")          the first programs for a new chip. Nothing may be connected to the seven pins
                    chip.load(open("program.bin", "rb").read())        made by `python3 chip/run.py FILE --image program.bin`
                    chip.records()                      what the program told its host since

The board drives ui and uio[7] and only listens on uio[6:0], the pins of the protocols. It uses the way in for slow hosts, so it does not matter how fast Python is.
Everything here is written for the MicroPython firmware of Tiny Tapeout as its documentation describes it. It ran against the Verilog with an imitation of that firmware, never on a board.
"""

from binascii import hexlify, unhexlify
from hashlib import sha256
import json
import time

CLEAR, START, SLOW, BEGIN, READ, STATUS = 0x81, 0x82, 0x03, 0x90, 0xE0, 0xF0


def clocks(want):
    """The bits of an answer that count: every bit but the two clock bytes of each record. Worked out from the headers of the answer
    itself, a record of 5 bytes or, with the top bit of its header, of 7, and the 0 that ends them. None if the answer is not such records.
    I-159, found by Astra: the board used to take the mask from the file, and a short one or one with a bit cleared let a wrong word pass"""
    mask, at = b"", 0
    while at < len(want) and want[at]:
        size = 7 if want[at] & 0x80 else 5
        mask += b"\xff\x00\x00" + b"\xff" * (size - 3)
        at += size
    if at != len(want) - 1:
        return None
    return mask + b"\xff"


def steps_of(path, digest):
    """The lines of the file after the first, one at a time, since the board has little memory. Raises ValueError after the last one if they
    are not, all together, what `digest` is the SHA-256 of. So whoever goes through the file to its end knows that it was the right one"""
    seen = sha256()
    with open(path) as f:
        f.readline()
        for line in f:
            seen.update(line.encode())
            yield line
    if hexlify(seen.digest()).decode() != digest:
        raise ValueError("%s is not as chip/bringup.py wrote it: the SHA-256 differs" % path)


def whole(path):
    """Goes through the file of steps, before the chip gets anything, and raises ValueError if it is not one to judge a chip by. Returns the
    SHA-256 of its steps.

    The first line has the SHA-256 of the rest, so a file in which one digit of a step changed is refused, whatever the digit was (I-172, I-173, found by
    Astra). Then what must hold for any file: the steps are numbered and all there. Every answer is whole records and the 0 after them. A conversation, and
    only a conversation, has a mask, and it is that of the clocks in the answer: in a program by itself every bit counts, since the host there does
    not speak while it runs (I-159 and I-167, found by Astra: the mask, and whether there was one, came from the file alone)."""
    with open(path) as f:
        first = json.loads(f.readline() or "{}")
    steps, digest, done = first.get("steps", 0), first.get("sha256"), 0
    if steps < 1:
        raise ValueError("%s does not say how many programs it has" % path)
    for line in steps_of(path, digest):         # to the end once, before anything in it is taken for a step
        pass
    for line in steps_of(path, digest):
        step = json.loads(line)
        done += 1
        if step["number"] != done or done > steps or not step["answer"]:
            raise ValueError("%s: program %r of %d came as number %d" % (path, step["number"], steps, done))
        mask, talks = clocks(unhexlify(step["answer"])), "say" in step
        if mask is None:
            raise ValueError("%s: the answer of %s is not whole records" % (path, step["name"]))
        if ("mask" in step) != talks or talks and (not step["say"] or unhexlify(step["mask"]) != mask):
            raise ValueError("%s: the mask of %s is not that of the clocks in its answer" % (path, step["name"]))
    if done != steps:
        raise ValueError("%s ends after %d of %d programs" % (path, done, steps))
    return digest


def find(name="tt_um_lanes", hz=48000000):
    """The chip on this board, awake"""
    from ttboard.demoboard import DemoBoard
    from ttboard.mode import RPMode
    tt = DemoBoard.get()
    tt.uio_oe_pico.value = 0                    # nobody but the chip on the seven pins, whatever ran before
    tt.mode = RPMode.ASIC_RP_CONTROL
    saved = tt.apply_configs                    # settings that somebody saved for this project could turn on the seven pins while it is selected
    tt.apply_configs = False
    try:
        if getattr(tt.shuttle, name).enable() is not True:
            raise RuntimeError("the board did not select " + name)        # another project may still be there, so no clock and no reset
    finally:
        tt.apply_configs = saved
    return Chip(tt, hz)


class Chip:
    def __init__(self, tt, hz=48000000):
        self.tt, self.hz = tt, hz
        self.wake()

    def wake(self):
        """Reset. Also the only way back if a message was cut off in the middle."""
        tt = self.tt
        tt.reset_project(True)
        self.strobe = 0
        tt.uio_in[7] = 0
        tt.uio_oe_pico.value = 0x80             # the strobe is ours, the other seven are not
        tt.ui_in.value = SLOW                   # asks for the slow way in, when reset ends
        tt.clock_project_PWM(self.hz)
        self.pause(16)
        tt.reset_project(False)
        self.pause(16)

    def pause(self, clocks):
        """At least this many clocks of the chip"""
        time.sleep_us(clocks * 1000000 // self.hz + 1)

    def put(self, byte):
        """One byte to the chip. It counts when uio[7] changes."""
        self.tt.ui_in.value = byte
        self.pause(2)
        self.strobe ^= 1
        self.tt.uio_in[7] = self.strobe
        self.pause(8)

    def ask(self, command):
        self.put(command)
        return int(self.tt.uo_out.value)

    def load(self, image):
        """Stop what runs, load these bytes and start them"""
        self.put(CLEAR)
        self.put(BEGIN)
        for b in image:
            self.put(b)
        self.put(START)

    def stop(self):
        self.put(CLEAR)

    def status(self, group):
        """Bit 0 still running, 1 room for a word, 2 a record was lost, 3 a timed instruction came late, 4 a lane did something illegal"""
        return self.ask(STATUS + group)

    def send(self, group, word):
        """A word for `take`. Waits until there is room. False if a second has passed and there is none."""
        for _ in range(1000):
            if self.status(group) & 2:
                for b in (group, word & 255, word >> 8):
                    self.put(b)
                return True
            time.sleep_us(1000)
        return False

    def share(self, register, word):
        """Write a shared register"""
        for b in (0x10 + register, word & 255, word >> 8):
            self.put(b)

    def records(self, most=1000):
        """[(kind from 1, group, lane, clock, values)], everything that waits"""
        out = []
        while len(out) < most:
            head = self.ask(READ)
            if not head:
                break
            r = [self.ask(READ) for _ in range(6 if head & 0x80 else 4)]
            values = tuple([r[k] | r[k + 1] << 8 for k in range(2, len(r), 2)])
            out.append((head >> 4 & 7, head >> 2 & 3, head & 3, r[0] | r[1] << 8, values))
        return out

    def check(self, path="checks.jsonl"):
        """Run the first programs and compare every byte that comes back. Returns the names of those that went wrong, so [] is good.
        In a conversation the bytes of the clocks do not count, and a word for which there was never room is wrong too.

        Raises ValueError, before anything is sent, if the steps in the file are not all there and as they were written, since a chip that was
        not tested is not good either. The file is read again to play it, so it ends in an error there too, if what it plays is not what it
        had checked (I-186, found by Astra: with the file cut short after the first load, three steps of 34 ran, and a broken chip got []).
        That is a ValueError at the end, or before that whatever error a line leads to that is no step any more (I-189).
        What was printed until then does not count."""
        bad = []
        for line in steps_of(path, whole(path)):
            step = json.loads(line)
            want = unhexlify(step["answer"])
            talks = "say" in step           # a conversation: words and shared registers after the start. The clocks in its records depend on how fast we are
            mask = clocks(want) if talks else b"\xff" * len(want)
            self.load(unhexlify(step["image"]))
            said = True
            if talks:
                self.pause(step["first"])
                for to_group, number, word in step["say"]:
                    if to_group:
                        said = self.send(number, word) and said
                    else:
                        self.share(number, word)
            self.pause(step["wait"])
            got = bytes([self.ask(READ) for _ in want])
            status = bytes([self.status(g) for g in range(3)])
            good = said and status == unhexlify(step["status"]) and len(got) == len(want) == len(mask) and all(g & m == w & m for g, w, m in zip(got, want, mask))
            print(step["name"], "good" if good else "WRONG: %r %r instead of %r %s" % (got, status, want, step["status"]))
            if not good:
                bad.append(step["name"])
        return bad
