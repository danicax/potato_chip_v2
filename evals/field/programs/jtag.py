"""JTAG, 1 MHz: the port through which chips are tested and programmed. p0 TCK, p1 TMS, p2 TDI, p3 TDO.
The program plays TMS and TDI from a table, up to 15 bits at once, and tells the host what came back on TDO. The other device has a 4-bit instruction
register and knows IDCODE (0010) and BYPASS (1111)."""
from typing import NamedTuple

from evals.field.grid import clocked


class Case(NamedTuple):
    name: str
    scans: list                 # (register, how many bits, value)
    idcode: int


WIRES = {"p0": "push-pull", "p1": "push-pull", "p2": "push-pull", "p3": "push-pull"}
STACK = [("jtag", {"tck": 0, "tms": 1, "tdi": 2, "tdo": 3}, {})]
LEFT_OUT = {"bit-tdi", "bit-tdo"}
AFTER = {0: (24, "the clock falls once more"), 3: (None, "the other device lets go of it, so it has random levels")}


def together(rows):
    """The standard leaves the times to the parts. Ours: 400 ns low and high, and TMS and TDI stand 200 ns before the clock rises and behind it"""
    return clocked(rows, 0, 19.2, 19.2, (0, None), {1: (9.6, 9.6), 2: (9.6, 9.6)})


def cases():
    return [Case("identity after reset", [("DR", 32, 0)], 0x4BA00477),
            Case("identity asked for", [("IR", 4, 2), ("DR", 32, 0xFFFFFFFF)], 0x80000001),
            Case("bypass", [("IR", 4, 15), ("DR", 9, 0b101100111)], 0x12345679),
            Case("there and back", [("IR", 4, 15), ("DR", 5, 0b10011), ("IR", 4, 2), ("DR", 32, 0x00FF55AA)], 0x7FFFFFFF)]


def steps(case):
    """[(TMS, TDI)] for every clock"""
    out = [(1, 0)] * 5 + [(0, 0)]
    for register, count, value in case.scans:
        out += [(1, 0)] * (2 if register == "IR" else 1) + [(0, 0)] * 2
        out += [(int(k == count - 1), value >> k & 1) for k in range(count)] + [(1, 0), (0, 0)]
    return out


def limit(case):
    return 400 + 70 * len(steps(case))


def replies(case):
    """What the device sends in each scan, worked out from its two registers"""
    instruction = 2
    for register, count, value in case.scans:
        if register == "IR":
            yield 0b0001
            instruction = value
        else:
            yield case.idcode if instruction == 2 else value << 1 & (1 << count) - 1


def shown(case):
    states = ["SELECT-DR-SCAN", "SELECT-IR-SCAN", "TEST-LOGIC-RESET", "TEST-LOGIC-RESET", "TEST-LOGIC-RESET", "RUN-TEST/IDLE"]
    out = [(s.lower(), s) for s in states]
    for (register, count, value), reply in zip(case.scans, replies(case)):
        names = ["SELECT-DR-SCAN"] + ["SELECT-IR-SCAN"] * (register == "IR") + [f"CAPTURE-{register}"] + [f"SHIFT-{register}"] * count + [f"EXIT1-{register}"]
        out += [(s.lower(), s) for s in names]
        for wire, bits in (("TDI", value), ("TDO", reply)):
            out.append((f"bitstring-{wire.lower()}", f"{register} {wire}: {bits:0{count}b} (0x{bits:x}), {count} bits"))
        out += [(s.lower(), s) for s in (f"UPDATE-{register}", "RUN-TEST/IDLE")]
    return out[:-1]             # a state is shown when the next clock comes


def peer(case):
    """Follows TMS at the rising edge, and changes TDO after the falling one."""
    after = {"RESET": ("IDLE", "RESET"), "IDLE": ("IDLE", "SELECT DR"), "SELECT DR": ("CAPTURE DR", "SELECT IR"), "SELECT IR": ("CAPTURE IR", "RESET")}
    for r in ("DR", "IR"):
        after |= {f"CAPTURE {r}": (f"SHIFT {r}", f"EXIT {r}"), f"SHIFT {r}": (f"SHIFT {r}", f"EXIT {r}"), f"EXIT {r}": (f"PAUSE {r}", f"UPDATE {r}"),
                  f"PAUSE {r}": (f"PAUSE {r}", f"EXIT2 {r}"), f"EXIT2 {r}": (f"SHIFT {r}", f"UPDATE {r}"), f"UPDATE {r}": ("IDLE", "SELECT DR")}
    state, instruction, shift, length, tdo, clock = "RESET", 2, 0, 1, "Z", "0"
    while True:
        row = yield {"p0": "Z", "p1": "Z", "p2": "Z", "p3": tdo}
        old, clock = clock, row["p0"].level if row["p0"].level in "01" else clock
        if (old, clock) == ("0", "1"):
            if state == "CAPTURE IR":
                shift, length = 1, 4
            elif state == "CAPTURE DR":
                shift, length = (case.idcode, 32) if instruction == 2 else (0, 1)
            elif state.startswith("SHIFT"):
                shift = shift >> 1 | int(row["p2"].level) << length - 1
            elif state == "UPDATE IR":
                instruction = shift
            elif state == "RESET":
                instruction = 2
            state = after[state][int(row["p1"].level)]
        elif (old, clock) == ("1", "0"):
            tdo = str(shift & 1) if state.startswith("SHIFT") else "Z"


def program(case):
    data, all_steps = {}, steps(case)
    for k in range(0, len(all_steps), 15):
        part = all_steps[k:k + 15]
        data[k // 15 * 2] = sum(tms << n for n, (tms, _) in enumerate(part)) | 1 << len(part)
        data[k // 15 * 2 + 1] = sum(tdi << n for n, (_, tdi) in enumerate(part))
    data[(len(all_steps) + 14) // 15 * 2] = 0
    return [("""
        drive p0 0
        drive p1 1
        drive p2 0
        set A 0
part:   ld S A 0                ; TMS, the first bit lowest, and a one above the last. 0 is the end
        if S == 0 end
        ld B A 1                ; TDI
        add A 2
        put A 0
        set A 0
bit:    if S & 1 m1
        drive p1 0
        goto tdi
m1:     drive p1 1
tdi:    if B & 1 d1
        drive p2 0
        goto go
d1:     drive p2 1
go:     shr B 1
        sleep 16
        sample p3
        drive p0 1              ; both sides read on this edge
        shl A 1
        branch 0 low
        or A 1
low:    sleep 20
        drive p0 0
        shr S 1
        if S != 1 bit
        host byte A             ; TDO, the last bit lowest
        get A 0
        goto part
end:    sleep 1
""", 1, data)]


def told(case):
    """The same bits in words of 15, with every other clock's TDO unknown: [(value, mask)]"""
    bits = [(0, 0)] * 6
    for (register, count, _), reply in zip(case.scans, replies(case)):
        bits += [(0, 0)] * (4 if register == "IR" else 3) + [(reply >> k & 1, 1) for k in range(count)] + [(0, 0)] * 2
    out = []
    for k in range(0, len(bits), 15):
        value = mask = 0
        for level, known in bits[k:k + 15]:
            value, mask = value << 1 | level, mask << 1 | known
        out.append((value, mask))
    return out
