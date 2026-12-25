"""JTAG: a debugger reads the memory of an STM32. p0 TCK, p1 TMS, p2 TDI, p3 TDO. Two groups run the same program, which follows all 16 states of the test
port from TMS alone, and collect TDI and TDO."""
import re

from evals.field.heard import Piece

STACK = [("jtag", {"tck": 0, "tms": 1, "tdi": 2, "tdo": 3}, {})]
FILE = "jtag/olimex_stm32-h103/olimex_stm32-h103_cmd_stm32f1x_mdw_10s.sr"
PIECES = [Piece("a debugger asks", FILE, {"p0": 3, "p1": 2, "p2": 1, "p3": 4}, 88, 92)]


def said(lines, piece):
    """[(wire, register, bits)], the bit that was sent last first"""
    out = []
    for kind, text in lines:
        if kind in ("bitstring-tdi", "bitstring-tdo"):
            register, wire, bits = re.match(r"(IR|DR) (TDI|TDO): ([01]+) ", text).groups()
            out.append((wire, register, bits))
    return sorted(out, key=lambda entry: entry[0])          # first all of TDI, then all of TDO


def told(records, piece):
    out = []
    for wire, kinds in (("TDI", ("start", "byte", "stop")), ("TDO", ("timeout", "mask", "eop"))):
        bits = ""
        for kind, value in records:
            if kind == kinds[0]:
                register, bits = ("DR", "IR")[value], ""
            elif kind == kinds[1]:
                bits += bin(value)[3:]
            elif kind == kinds[2]:
                out.append((wire, register, (bits + bin(value)[3:])[::-1]))
    return [entry for entry in out if entry[2]]


def program(piece):
    clock = "wait p0 0\nwait p0 1\n"

    def wire(pin, begin, bits, end):
        return f"""
        goto idle
reset:  {clock} sample p1
        branch 1 reset
idle:   {clock} sample p1
        branch 0 idle
select: {clock} sample p1
        branch 1 selir
        set B 0
        goto capt
selir:  {clock} sample p1
        branch 1 reset
        set B 1
capt:   host {begin} B
        set S 1
        {clock} sample p1
        branch 1 exit1
shift:  {clock} in {pin}
        sample p1
        if S & 256 full
        branch 0 shift
        goto exit1
full:   host {bits} S
        set S 1
        branch 0 shift
exit1:  {clock} sample p1
        branch 1 update
pause:  {clock} sample p1
        branch 0 pause
        {clock} sample p1
        branch 0 shift
update: host {end} S
        {clock} sample p1
        branch 0 idle
        goto select
"""
    return [(wire("p2", "start", "byte", "stop"), 1), (wire("p3", "timeout", "mask", "eop"), 1)]
