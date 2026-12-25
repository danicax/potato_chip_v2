"""Turn the programs of arch/lanes.py into an image for chip/rtl/tt_lanes.sv.

A word is 32 bits:  [31:26] clocks minus one   [25:20] operation   [19:18] register R   [17:16] X: register A, B, S, or 3 for a literal (or address 0)
                    [14] flag   [12:11] level: 0, 1, 2 to let go   [10:8] pin, or kind of record from 1   [11:0] literal   [7:0] address, or literal of a record
An instruction with a label keeps it in [31:26] and [13:12] and takes one clock. The exceptions are in encode().
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arch.lanes import Lanes, data_room, fits
from arch.machine import KINDS, Fault

OPS = dict(add=0, sub=1, or_=3, xor=4, mov=5, shl=6, shr=7, mask=8, now=9, edge=10, when=11, get=12, ld=13, set=14, take=15,
           goto=21, branch=22, call=23, waitt=24, ret=25, drive=32, shift=33, drivet=34, sample=35, samplet=37, wait=38, change=39, until=40,
           halt=48, sleep=49, load8=50, loop=51, st=52, put=53, post=54, host=55)
OPS.update({"and": 2, "or": 3, "in": 36, "==": 16, "!=": 17, "<": 18, ">=": 19, "&": 20})
REG = dict(A=0, B=1, S=2)


def encode(op, a, clocks):
    """One instruction as assembled by Lanes.assemble: names of registers and levels, numbers for pins and labels."""
    def x(v, top=4095):
        if isinstance(v, str):
            return REG[v] << 16
        if v > top:
            raise Fault(f"{v} does not fit in {op}")
        return 3 << 16 | v

    def label(n):
        if clocks != 1:
            raise Fault(f"{op} cannot take extra clocks")
        return (n >> 2) << 26 | (n & 3) << 12

    level = lambda v: {"0": 0, "1": 1, "Z": 2, 0: 0, 1: 1}[v] << 11
    r = lambda v: REG[v] << 18
    time = clocks - 1 << 26
    code = OPS.get(op, 0) << 20
    if op == "if":
        return OPS[a[1]] << 20 | r(a[0]) | x(a[2]) | label(a[3])
    if op in ("goto", "branch", "call", "waitt"):
        code |= label(a[{"goto": 0, "branch": 1, "call": 0, "waitt": 3}[op]])
        return code | {"goto": lambda: 0, "branch": lambda: level(a[0]), "call": lambda: int(a[1], 2) << 4,
                       "waitt": lambda: a[0] << 8 | level(a[1]) | r(a[2])}[op]()
    if op == "ret":
        return code | level(a[0]) | (time if clocks == 1 else label(0))
    code |= time
    if op in ("add", "sub", "and", "or", "xor", "mov", "shl", "shr", "mask"):
        return code | r(a[0]) | x(a[1])
    if op == "set":
        if a[1] > 0xFFFF:
            raise Fault("set takes 16 bits")
        return code | r(a[0]) | a[1]
    if op in ("now", "when", "take", "until"):
        return code | r(a[0])
    if op == "edge":
        return code | r(a[0]) | a[1] << 8
    if op in ("get", "put", "post"):
        return code | r(a[0]) | a[1]
    if op in ("ld", "st"):
        if a[1] != 0 and not isinstance(a[1], str):
            raise Fault("the address register must be A, B, S or 0")
        return code | r(a[0]) | (REG[a[1]] if a[1] != 0 else 3) << 16 | a[2] & 255
    if op == "drive":
        return code | a[0] << 8 | level(a[1])
    if op == "drivet":
        return code | a[0] << 8 | level(a[1]) | r(a[2])
    if op == "samplet":
        return code | a[0] << 8 | r(a[1]) | (1 << 14 | level(a[2]) if len(a) > 2 else 0)
    if op == "shift":
        return code | a[0] << 8 | (len(a) > 1) << 14
    if op in ("sample", "in", "change"):
        return code | a[0] << 8
    if op == "wait":
        return code | a[0] << 8 | level(a[1])
    if op == "sleep":
        if clocks != 1:
            raise Fault("sleep cannot take extra clocks")
        return code & 0x3FFFFFF | a[0] - 1
    if op == "load8":
        return code | int(a[0], 2) << 4
    if op == "loop":
        return OPS["loop"] << 20 | a[0] | a[1] - 1 << 7
    if op == "host":
        words = a[1:] or [0]
        code |= KINDS.index(a[0]) + 1 << 8 | x(words[0], 255)
        if len(words) == 2:
            if not isinstance(words[1], str):
                raise Fault("the second word of a record comes from a register")
            code |= 1 << 14 | r(words[1])
        return code
    raise Fault(f"no encoding for {op}")


def image(pins, program, idle=None):
    """Bytes for the loader. `pins` names the pins from uio[0] up, and `idle` the levels they drive before the first instruction."""
    program = [(*p, {})[:3] if isinstance(p, tuple) else (p, 1, {}) for p in program]
    names = Lanes(pins, most=4)
    out = bytearray()
    high = sum(1 << i for i, p in enumerate(pins) if (idle or {}).get(p) == "1")
    drive = sum(1 << i for i, p in enumerate(pins) if (idle or {}).get(p) in ("0", "1"))
    turns = [k - 1 for _, k, _ in program]
    out += bytes([0x20, 0, 1, high, drive, sum(t << 2 * g for g, t in enumerate(turns[:4]))])
    for g, (text, _, data) in enumerate(program):
        code = names.assemble(text)
        words = [encode(*line) for line in code] + [OPS["halt"] << 20]
        fits(code, data)
        uses_data = bool(data) or any(op in ("ld", "st") for op, _, _ in code)
        room = data_room(len(code))
        if uses_data and room:              # data word d is in memory word 255 - d / 2, low half first. All are sent, because the memory powers up with anything in it
            pairs = [data.get(a, 0) | data.get(a + 1, 0) << 16 for a in range(room - 2, -2, -2)]
            out += bytes([g, 256 - len(pairs), len(pairs)]) + b"".join(w.to_bytes(4, "little") for w in pairs)
        out += bytes([g, 0, len(words) & 255]) + b"".join(w.to_bytes(4, "little") for w in words)
    return bytes(out)
