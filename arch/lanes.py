"""The three candidates of tasks/T-005.md: lanes that never compete, so no lane can move another lane's pin change.

  A   Lanes(pins)              three groups of one lane
  B   Lanes(pins, groups=6)    six groups of one lane
  C   Lanes(pins, most=4)      three groups, each set at load time to run one, two or four lanes

A program is a list with one entry per group: a text, or (text, k) for k lanes that all run that text, or (text, k, {address: word}) to load data memory too.
Lane j of k starts with j in register B.
Everything in arch/machine.py holds except the arbiter. Instead:

  turns      lane j of k issues only on clocks with clock % k == j. Waits are still checked on every clock
  pins       every lane reads the pins by itself. If two lanes write one pin on the same clock, the lower group wins, then the lower lane
  memory     `together`, which is how the chip is built: a group has one memory of 256 words of 32 bits for instructions and data. 256 data words of 16 bits take the
             upper half, so a program that uses them has at most 127 instructions. ld and st use the turn on which their own lane would have fetched its next
             instruction: two turns in all with two or four lanes, three clocks with one lane.
             `own`: every group has a second memory of 256 words for data, so ld and st never wait.
             Otherwise there is one memory, and a table gives the group whose turn it is. It is stepped on every clock. A group without a turn may not use memory
  shared     eight registers for all lanes. Values written to one register on the same clock are combined with OR
  host       every group has a queue of QUEUE records. A lane never waits for it: a record that finds it full is lost, and `full` keeps the clock of the first loss.
             The host reads all queues as one stream of bytes, record by record, group after group. read() gives the byte of this clock and moves on.
             Unless `manual` is set, the model's host reads one byte every PACE clocks.
             `records` lists [clock issued, lane, kind, value, clock its last byte was read]. `host` is the same without lane and delivery, for the judges
  faults     an illegal instruction stops its own lane for good and leaves the pins alone. `faults` lists (clock, lane, reason). Other lanes carry on

  loops      at most 15 instructions, run at most 256 times. A jump may not stand inside one, so the hardware need not check for it
  shift      shifts in zeros once the eight bits are used up, as today's chip does

Added instructions:

  take R           next word that the host sent to this group. Waits until there is one

  get R N    put R N    read or write shared register N. A write is seen from the next clock on
  post R N         shared register N = N or R. Any number of lanes may post on the same clock, and every bit counts. A `put` on that
                   clock comes first, so a post is never lost
  when R           clock on which this lane's newest wait for a pin ended: the clock of the edge, or of the wait itself if the pin was already there.
                   The chip only counts up to 15 clocks, so use it at once. Later it gives the clock 15 clocks ago
  samplet P R [V]  sample P as an instruction issued at clock R would, then go on. With V, go on only once P is V: at once if the sample was V, and `when` then
                   gives the clock of the sample. Else at the first later clock on which it is
  drivet P V R     drive P as an instruction issued at clock R would, then go on
Both act at once if clock R has passed, and then set the lane's `late` mark, which a test can look at.
"""

import re

from arch.machine import KINDS, SHAPE, Context, Fault, Machine, assemble

QUEUE, PACE, SHARED = 4, 4, 8
JUMPS = {"if", "goto", "branch", "call", "ret", "waitt", "loop"}


class Waiting:
    """A record in a queue."""

    def __init__(self, record, wide):
        self.record, self.wide = record, wide


def data_room(instructions):
    """Data words beside this many instructions. Both share 256 words of 32 bits: the program and the halt behind it from the bottom, two data words each from the top."""
    return min(256, 2 * (255 - instructions))


def fits(code, data):
    """Refuses what can be seen before the start to reach into the program. An address that a register gives is only known when the program runs: the model then stops, and the chip does not."""
    if any(not 0 <= a <= 255 or not 0 <= w <= 0xFFFF for a, w in data.items()):
        raise Fault("data has 256 words of 16 bits")
    room = data_room(len(code))
    if len(code) > 255 or any(a >= room for a in data):
        raise Fault(f"a group holds 255 instructions. Beside {len(code)} there is room for {max(0, room)} data words")
    for op, a, _ in code:
        if op in ("ld", "st") and (room == 0 or a[1] == 0 and a[2] & 255 >= room):
            raise Fault(f"{op} {a[0]} {a[1]} {a[2]} would reach into the program. Beside {len(code)} instructions there is room for {room} data words")


class Lane(Context):
    queued = property(lambda self: len(self.queue))  # records waiting for the host


class Lanes(Machine):
    shape = {**SHAPE, "samplet": "pr?", "when": "r", "post": "rn", "take": "r", "drivet": "pvr", "get": "rn", "put": "rn"}

    def __init__(self, pins, idle=None, groups=3, most=1, own=False, turns=None, together=False):
        super().__init__(pins, idle, groups)
        self.most, self.own, self.turns = most, own or together, turns or tuple(range(groups))
        self.together = together
        self.offset = 0                     # what the programs' clock showed on the first cycle

    def assemble(self, text):
        code = assemble(text, self.names, self.shape)
        for at, (op, a, _) in enumerate(code):
            if op in ("get", "put", "post") and a[1] >= SHARED or op == "sleep" and not 1 <= a[0] <= 4096 or \
                    op == "loop" and not (1 <= a[0] <= 15 and 1 <= a[1] <= 256 and at + 1 + a[0] <= len(code)):
                raise Fault(f"bad operand in {op}")
            if op == "loop" and any(code[i][0] in JUMPS for i in range(at + 1, at + 1 + a[0])):
                raise Fault("a jump inside a hardware loop")
        return code

    before = None           # levels of the pins before the start, {pin: level}. Without it, the first levels that drive() gets have been there all along

    def drive(self, pins):
        super().drive(pins)
        if self.together and self.cycle == 0:       # the chip's inputs always listen, also before the start. So a pin that was low all along has not changed
            self.meta = self.sensed = self.pad if self.before is None else [int(self.before[p]) for p in self.names]

    def load(self, program):
        program = [(*p, {})[:3] if isinstance(p, tuple) else (p, 1, {}) for p in program]
        if any(k not in (1, 2, 4) or k > self.most for _, k, _ in program):
            raise Fault("a group runs 1, 2 or 4 lanes, and only if the design has them")
        super().load([text for text, _, _ in program])
        for c, (_, _, data) in zip(self.contexts, program):
            if self.together:
                fits(c.code, data)
            elif any(not 0 <= a <= 255 or not 0 <= w <= 0xFFFF for a, w in data.items()):
                raise Fault("data has 256 words of 16 bits")
        groups, self.contexts = self.contexts, []
        for g, (c, (_, k, _)) in enumerate(zip(groups, program)):
            for j in range(k):
                lane = Lane(c.code)
                lane.group, lane.index, lane.lanes, lane.late = g, j, k, False
                lane.r["B"] = j
                lane.queue, lane.when, lane.resting, lane.number = [], 0, -1, len(self.contexts)
                self.contexts.append(lane)
                if any(op in ("ld", "st") for op, _, _ in c.code) and not own_or_met(self, lane):
                    raise Fault("this lane's clocks never meet its memory turns")
        self.memories = [[0] * 256 for _ in range(self.limit if self.own else 1)]
        for g, (_, _, data) in enumerate(program):
            for address, word in data.items():
                self.memories[g if self.own else 0][address] = word
        self.words += sum(len(data) for _, _, data in program)
        self.shared, self.written = [0] * SHARED, {}
        queues = [[] for _ in program]
        for c in self.contexts:
            c.queue = queues[c.group]
        self.queues, self.sent = queues, [[] for _ in program]
        self.full, self.faults, self.records = None, [], []
        self.manual, self.reading, self.position, self.next_group, self.popped = False, None, 0, 0, None
        return self.drives()

    def may_issue(self, c):
        if not c.ready() or self.cycle % c.lanes != c.index or self.cycle <= c.resting:
            return False
        op = c.code[c.pc][0]
        if op in ("ld", "st"):
            return self.own or self.turns[self.cycle % len(self.turns)] == c.group
        return op != "take" or bool(self.sent[c.group])

    def give(self, group, word):
        """The host sends one word to a group."""
        self.sent[group].append(word & 0xFFFF)

    def write(self, number, word):
        """The host puts a value into a shared register on the coming clock, like a lane would."""
        self.written[number] = word & 0xFFFF

    def read(self):
        """The host reads a byte on the coming clock. 0 means that no record is waiting. The layout is described in chip/rtl/tt_lanes.sv."""
        if self.reading is None:
            order = [(self.next_group + i) % self.limit for i in range(self.limit)]
            self.reading = next((g for g in order if g < len(self.queues) and self.queues[g]), None)
            if self.reading is None:
                return 0
        waiting = self.queues[self.reading][0]
        clock, number, kind, value, _ = waiting.record
        clock += self.offset
        wide = waiting.wide
        lane = self.contexts[number]
        who = lane.group << 2 | lane.index if self.most > 1 else lane.group
        data = [wide << 7 | KINDS.index(kind) + 1 << 4 | who, clock & 255, clock >> 8 & 255] + [value >> 8 * i & 255 for i in range(4 if wide else 2)]
        byte = data[self.position]
        self.position += 1
        if self.position == len(data):
            self.popped, self.position, self.next_group, self.reading = self.reading, 0, (self.reading + 1) % self.limit, None
        return byte

    def grants(self):
        return [i for i, c in enumerate(self.contexts) if self.may_issue(c)]

    def tick(self):
        self.puts, self.posts = {}, {}
        if not self.manual and self.cycle % PACE == 0:
            self.read()
        super().tick()
        for n, value in self.written.items():       # the host puts like a lane
            self.puts[n] = self.puts.get(n, 0) | value
        self.written = {}
        for n, value in self.puts.items():
            self.shared[n] = value
        for n, value in self.posts.items():
            self.shared[n] |= value

    def issue(self, c):
        self.memory = self.memories[c.group if self.own else 0]
        self.stores, op = {}, c.code[c.pc][0]
        try:
            super().issue(c)
        except Fault as e:
            c.code, c.pc, c.waiting, c.loop, self.stores = c.code[:0], 0, None, None, {}
            self.faults.append((self.cycle, c.number, str(e)))
        for address, value in self.stores.items():  # nobody else uses this memory on this clock
            self.memory[address] = value
        if self.together and op in ("ld", "st"):    # the memory is read or written instead of fetching this lane's next instruction
            c.resting = self.cycle + max(c.lanes, 2)
        self.stores = {}

    def put(self, c, pin, value):
        first = self.driven.setdefault(pin, (c.number, value))
        if c.number <= first[0]:  # a timed drive can wake after a higher lane has written
            self.driven[pin] = (c.number, value)
            self.out[pin] = value

    def tell(self, c, kind, value):
        if len(c.queue) >= QUEUE:
            self.full = self.cycle if self.full is None else self.full
            return
        super().tell(c, kind, value)
        self.records.append([self.cycle, c.number, kind, value, None])
        c.queue.append(Waiting(self.records[-1], len(c.code[c.pc - 1][1]) > 2))

    def after(self, now):
        if self.popped is not None:
            self.queues[self.popped].pop(0).record[4] = self.cycle
            self.popped = None

    def wake(self, c):
        kind, pin, level, deadline, _ = c.waiting
        if kind in ("sample", "drive"):
            if self.passed(deadline):
                c.waiting = None
                self.act(c, kind, pin, level)
        else:
            super().wake(c)
            if c.waiting is None and pin is not None and self.sensed[pin] == level:
                c.when = self.cycle

    def act(self, c, kind, pin, level):
        if kind == "sample":
            c.last = self.sensed[pin]
            if level == c.last:
                c.when = self.cycle
            elif level is not None:
                c.waiting = ("pin", pin, level, None, None)
        else:
            self.put(c, pin, level)

    def run(self, c, op, a):
        if self.together and op in ("ld", "st"):
            address, room = (0 if a[1] == 0 else self.value(c, a[1])) + a[2] & 255, data_room(len(c.code))
            if address >= room:                 # the chip would read or overwrite the program
                raise ValueError(f"lane {c.number} uses data word {address}, but beside {len(c.code)} instructions there are only {room}")
        if op in ("samplet", "drivet"):
            kind, pin = op[:-1], a[0]
            level, deadline = (a[1], c.r[a[2]]) if op == "drivet" else (a[2] if len(a) > 2 else None, c.r[a[1]])
            if self.passed(deadline):
                c.late |= deadline != self.clock
                self.act(c, kind, pin, level)
            else:
                c.waiting = (kind, pin, level, deadline, None)
        elif op == "get":
            c.r[a[0]] = self.shared[a[1]]
        elif op == "put":
            self.puts[a[1]] = self.puts.get(a[1], 0) | c.r[a[0]]
        elif op == "post":
            self.posts[a[1]] = self.posts.get(a[1], 0) | c.r[a[0]]
        elif op == "take":
            c.r[a[0]] = self.sent[c.group].pop(0)
        elif op == "shift" and not c.literal:
            self.put(c, a[0], "0")
        elif op == "when":
            c.r[a[0]] = self.clock - min(15, self.cycle - c.when) & 0xFFFF
        elif op == "host":
            super().run(c, op, a)
            self.queue_free = 0                 # no other lane waits for a two-word record
        else:
            super().run(c, op, a)
            pin = self.sensed[a[0]] if op in ("wait", "change", "waitt") else None
            if pin is not None and c.waiting is None and pin == (1 - c.last if op == "change" else a[1]):
                c.when = self.cycle


def own_or_met(machine, lane):
    """Does a lane that issues on every k-th clock ever do so on its group's memory turn?"""
    return machine.own or any(machine.turns[t % len(machine.turns)] == lane.group
                              for t in range(lane.index, 4 * len(machine.turns), lane.lanes))
