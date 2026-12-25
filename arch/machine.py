"""Cycle model shared by the three designs in tasks/T-004.md.

One step is one rising clock edge. Everything an instruction reads is the state before that edge, as in the RTL.
The instructions marked Pulse behave exactly like pulse/rtl/tt_pulse.sv, which arch/tests/test_rtl.py checks clock for clock.

  Pulse     drive P 0|1|Z    wait P 0|1    sample P    branch 0|1 LABEL    sleep N    load8 BITS    shift P [open]
            loop SPAN COUNT  call LABEL BITS    ret 0|1    change P (wait until P differs from the last sampled bit)
  Added     in P             sample P, and shift it into S from the right
            set R N          R = N
            add sub and or xor mov R X        X is a register or a number below 4096
            shl shr R N      mask R N         shift by N; R = 1 << N, where N may be a register and only its low 4 bits count
            if R OP X LABEL  OP is == != < >= (unsigned) or & (any common bit)
            goto LABEL
            now R            edge R P         current clock; clock of the newest edge seen on P
            until R          waitt P V R LABEL    wait for clock R; wait for P == V, or go to LABEL at clock R
            ld R X N         st R X N         data memory word X + N, where X is a register or 0
            host KIND [X [Y]]    send a record to the host. Y supplies bits 16 to 31 and makes it take the queue for two clocks

Registers are A, B (general) and S (input shift), 16 bits each and private to a context. Any instruction may end in @N to
take N clocks in all. A read from data memory takes two clocks. Text after ; is a comment.
"""

import re

MASK = 0xFFFF
REGISTERS = ("A", "B", "S")
SHAPE = {"drive": "pv", "wait": "pb", "sample": "p", "change": "p", "branch": "bl", "sleep": "n", "load8": "t", "shift": "p?", "loop": "nn",
         "call": "lt", "ret": "b", "in": "p", "set": "rn", "shl": "rx", "shr": "rx", "mask": "rx", "if": "rcxl", "goto": "l",
         "now": "r", "edge": "rp", "until": "r", "waitt": "pbrl", "ld": "rxn", "st": "rxn", "host": "k??",
         **dict.fromkeys(("add", "sub", "and", "or", "xor", "mov"), "rx")}
KINDS = ("byte", "start", "stop", "timeout", "error", "eop", "mask")


class Fault(Exception):
    pass


def number_(a):
    """17 or 0x11, or None if it is not a number."""
    return int(a, 0) if re.fullmatch(r"0x[0-9a-fA-F]+|[1-9]\d*|0+", a) else int(a) if a.isdigit() else None


def assemble(text, pins, shape=SHAPE):
    """One context's program as a list of (op, args, clocks). Labels become addresses."""
    code, labels = [], {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.split(";")[0].strip()
        while True:
            m = re.match(r"(\w+):\s*", line)
            if not m:
                break
            if m[1] in labels:
                raise Fault(f"line {number}: label {m[1]} used twice")
            labels[m[1]] = len(code)
            line = line[m.end():]
        if not line:
            continue
        words = line.split()
        clocks = 1
        if words[-1].startswith("@"):
            clocks = int(words.pop()[1:])
        op, args = words[0], words[1:]
        need = shape.get(op)
        if need is None or not len(need.rstrip("?")) <= len(args) <= len(need):
            raise Fault(f"line {number}: cannot read {line!r}")
        if not 1 <= clocks <= 64:
            raise Fault(f"line {number}: @N must be 1 to 64")
        code.append((number, op, args, clocks, need))
    out = []
    for number, op, args, clocks, need in code:
        done = []
        for kind, a in zip(need, args):
            ok = {"p": a in pins, "v": a in ("0", "1", "Z"), "b": a in ("0", "1"), "l": a in labels, "r": a in REGISTERS,
                  "n": number_(a) is not None, "t": re.fullmatch("[01]{8}", a), "c": a in ("==", "!=", "<", ">=", "&"),
                  "x": a in REGISTERS or (number_(a) if number_(a) is not None else 4096) < 4096, "k": a in KINDS}
            ok["?"] = a == "open" if op == "shift" else ok["x"]
            ok = ok[kind]
            if not ok:
                raise Fault(f"line {number}: bad operand {a!r} in {op}")
            done.append(pins.index(a) if kind == "p" else labels[a] if kind == "l" else
                        number_(a) if kind in "nb" or kind in "x?" and number_(a) is not None else a)
        out.append((op, done, clocks))
    return out


class Context:
    """One hardware thread. `copy` is what an idealised fork duplicates."""

    def __init__(self, code):
        self.code, self.pc, self.delay, self.age = code, 0, 4, 0
        self.waiting = None
        self.last, self.literal, self.link = 0, "", None
        self.loop = None
        self.r = dict.fromkeys(REGISTERS, 0)

    def ready(self):
        return self.waiting is None and self.delay == 0 and self.pc < len(self.code)


class Machine:
    """Follows the Backend protocol in evals/pins.py: load, drive, step. `host` holds what the chip told its host."""

    def __init__(self, pins, idle=None, contexts=3):
        self.names, self.limit = list(pins), contexts
        self.idle = dict(idle or {})

    def assemble(self, text):
        return assemble(text, self.names)

    def load(self, program):
        """`program` is a list of source texts, one per context."""
        if not 1 <= len(program) <= self.limit:
            raise Fault("too many programs")
        self.contexts = [Context(self.assemble(text)) for text in program]
        self.words = sum(len(c.code) for c in self.contexts)
        if any(len(c.code) > 256 for c in self.contexts):
            raise Fault("a context holds at most 256 words")
        n = len(self.names)
        self.out = [self.idle.get(p, "Z") for p in self.names]
        self.pad, self.meta, self.sensed = [1] * n, [1] * n, [1] * n
        self.edges = [0] * n
        self.clock, self.host, self.memory = 0, [], [0] * 256  # clock is what programs see: 16 bits
        self.cycle = 0                                          # the same count without wrapping, for the host log
        self.used_memory = False
        self.queue_free = 0  # cycle from which the host queue can take another record
        self.issued = 0
        return self.drives()

    def drives(self):
        return dict(zip(self.names, self.out))

    def drive(self, pins):
        self.pad = [int(pins[p]) for p in self.names]  # X and Z are refused: a real input would be undefined

    # What an instruction needs exclusively in its clock: the sampler, the host queue, the memory port, a pin.
    def needs(self, op, args):
        if op in ("sample", "in"):
            return ("sampler",)
        if op == "host":
            return ("queue",)
        if op in ("ld", "st"):
            return ("memory",)
        if op in ("drive", "shift"):
            return (args[0],)
        return ()

    def may_issue(self, c):
        return c.ready() and not (self.cycle < self.queue_free and "queue" in self.needs(*c.code[c.pc][:2]))

    def grants(self):
        """Oldest first, lower index on a tie, as in the RTL's three-lane arbiter."""
        want = [(i, c, self.needs(*c.code[c.pc][:2])) for i, c in enumerate(self.contexts) if self.may_issue(c)]
        out = []
        for i, c, need in want:
            blocked = any(set(need) & set(other) and (d.age > c.age or d.age == c.age and j < i)
                          for j, d, other in want if j != i)
            if not blocked:
                out.append(i)
        return out

    def passed(self, deadline):
        return (self.clock - deadline) & MASK < 0x8000

    def step(self, clocks):
        for _ in range(clocks):
            self.tick()
        return self.drives()

    def tick(self):
        granted = self.grants()
        self.stores, self.driven = {}, {}
        now, sensed = self.clock, self.sensed
        ready = [c.ready() for c in self.contexts]
        for i, c in enumerate(self.contexts):
            if c.waiting is not None:
                self.wake(c)
            elif c.delay:
                c.delay -= 1
            c.age = 0 if not ready[i] or i in granted else min(3, c.age + 1)
        for i in granted:
            self.issue(self.contexts[i])
        for address, value in self.stores.items():  # a load on the same clock still reads the old word
            self.memory[address] = value
        self.after(now)
        for p, (old, new) in enumerate(zip(sensed, self.meta)):
            if old != new:
                self.edges[p] = now + 1 & MASK  # readable on the first clock that sees the new level
        self.sensed, self.meta = self.meta, self.pad
        self.clock = now + 1 & MASK
        self.cycle += 1

    def after(self, now):
        """Hook for extensions that run beside the instructions."""

    def wake(self, c):
        kind, pin, level, deadline, target = c.waiting
        if pin is not None and self.sensed[pin] == level:
            c.waiting = None
        elif deadline is not None and self.passed(deadline):
            c.waiting = None
            if target is not None:
                c.pc = target

    def value(self, c, x):
        return c.r[x] if isinstance(x, str) else x

    def put(self, c, pin, value):
        if self.driven.setdefault(pin, value) != value:
            raise Fault("two strands drive one pin to different levels on the same clock")
        self.out[pin] = value

    def tell(self, c, kind, value):
        self.host.append((self.cycle, kind, value))

    def issue(self, c):
        op, a, clocks = c.code[c.pc]
        here = c.pc
        c.pc += 1
        self.issued += 1
        in_loop = c.loop is not None
        c.delay = clocks - 1
        self.run(c, op, a)
        if in_loop:
            if c.pc != here + 1:
                raise Fault("a jump inside a hardware loop")
            start, left, length, more = c.loop
            left -= 1
            if left == 0 and more:
                c.pc, left, more = start, length, more - 1
            c.loop = (start, left, length, more) if left else None

    def run(self, c, op, a):
        r = c.r
        if op == "drive":
            self.put(c, a[0], a[1])
        elif op == "shift":
            if not c.literal:
                raise Fault("shift without data")
            bit, c.literal = c.literal[0], c.literal[1:]
            self.put(c, a[0], "Z" if len(a) > 1 and bit == "1" else bit)
        elif op in ("sample", "in"):
            c.last = self.sensed[a[0]]
            if op == "in":
                r["S"] = (r["S"] << 1 | c.last) & MASK
        elif op == "wait":
            if self.sensed[a[0]] != a[1]:
                c.waiting = ("pin", a[0], a[1], None, None)
        elif op == "change":
            if self.sensed[a[0]] == c.last:
                c.waiting = ("pin", a[0], 1 - c.last, None, None)
        elif op == "waitt":
            if self.sensed[a[0]] != a[1]:
                if self.passed(r[a[2]]):
                    c.pc = a[3]
                else:
                    c.waiting = ("pin", a[0], a[1], r[a[2]], a[3])
        elif op == "until":
            if not self.passed(r[a[0]]):
                c.waiting = ("time", None, None, r[a[0]], None)
        elif op == "branch":
            if c.last == a[0]:
                c.pc = a[1]
        elif op == "goto":
            c.pc = a[0]
        elif op == "if":
            x, y = r[a[0]], self.value(c, a[2])
            if {"==": x == y, "!=": x != y, "<": x < y, ">=": x >= y, "&": bool(x & y)}[a[1]]:
                c.pc = a[3]
        elif op == "sleep":
            if not 1 <= a[0] <= 4096:
                raise Fault("sleep takes 1 to 4096 clocks")
            c.delay = a[0] - 1
        elif op == "load8":
            c.literal = a[0]
        elif op == "loop":
            if c.loop or not 1 <= a[0] <= 127 or a[1] < 1 or c.pc + a[0] > len(c.code):
                raise Fault("bad loop")
            c.loop = (c.pc, a[0], a[0], a[1] - 1)
        elif op == "call":
            if c.link is not None:
                raise Fault("nested call")
            c.link, c.pc, c.literal = c.pc, a[0], a[1]
        elif op == "ret":
            if c.link is not None and c.last == a[0]:
                c.pc = c.link
            c.link = None
        elif op == "set":
            r[a[0]] = a[1] & MASK
        elif op == "mov":
            r[a[0]] = self.value(c, a[1])
        elif op == "mask":
            r[a[0]] = 1 << (self.value(c, a[1]) & 15)
        elif op in ("add", "sub", "and", "or", "xor", "shl", "shr"):
            x, y = r[a[0]], self.value(c, a[1])
            r[a[0]] = {"add": x + y, "sub": x - y, "and": x & y, "or": x | y, "xor": x ^ y,
                       "shl": x << (y & 15), "shr": x >> (y & 15)}[op] & MASK
        elif op == "now":
            r[a[0]] = self.clock
        elif op == "edge":
            r[a[0]] = self.edges[a[1]]
        elif op in ("ld", "st"):
            self.used_memory = True
            address = (0 if a[1] == 0 else self.value(c, a[1])) + a[2] & 255
            if op == "ld":
                r[a[0]] = self.memory[address]
                c.delay = max(c.delay, 1)
            else:
                if self.stores.setdefault(address, r[a[0]]) != r[a[0]]:
                    raise Fault("two strands store different values in one word on the same clock")
        elif op == "host":
            low, high = [self.value(c, x) for x in (a[1:] + [0, 0])[:2]]
            self.tell(c, a[0], low | high << 16)
            if len(a) > 2:
                c.delay = max(c.delay, 1)
                self.queue_free = self.cycle + 2
        else:
            raise Fault(f"unknown operation {op}")
