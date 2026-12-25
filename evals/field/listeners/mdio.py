"""MDIO: a computer reads and writes the registers of an Ethernet chip, a LAN8720A. p0 MDC, p1 MDIO. The chip waits for 32 ones and then takes 32 bits."""
import re

from evals.field.heard import Piece

STACK = [("mdio", {"mdc": 0, "mdio": 1}, {})]
PIECES = [Piece("read, write, read", "mdio/lan8720a/lan8720a_read_write_read.sr", {"p0": 0, "p1": 1}, 0, 1),
          Piece("all registers", "mdio/lan8720a/lan8720a_read_all_plugged.sr", {"p0": 0, "p1": 1}, 0, 3)]


def said(lines, piece):
    out = []
    for kind, text in lines:
        if kind == "decode":
            way, word, device, register = re.fullmatch(r"(READ|WRITE): +([0-9A-F]{4}) PHYAD: (\d+) REGAD: (\d+)", text).groups()
            out.append((way, int(device), int(register), int(word, 16)))
    return out


def told(records, piece):
    values = [v for _, v in records]
    return [({1: "WRITE", 2: "READ"}.get(a >> 12 & 3), a >> 7 & 31, a >> 2 & 31, b) for a, b in zip(values[::2], values[1::2])]


def program(piece):
    return [("""
hunt:   set B 0
ones:   wait p0 0
        wait p0 1
        sample p1
        branch 0 zero
        add B 1
        goto ones
zero:   if B < 32 hunt
        set S 0
        loop 3 15
        wait p0 0
        wait p0 1
        in p1
        host byte S
        loop 3 16
        wait p0 0
        wait p0 1
        in p1
        host byte S
        goto hunt
""", 1)]
