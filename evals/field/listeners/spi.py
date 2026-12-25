"""SPI: a display driver MAX7301, a memory X2444, and a computer that talks to itself. p0 select, p1 clock, p2 and p3 the two data wires, read at the rise of the clock.
Two groups run the same program, one for each data wire. Select ends a byte that is not whole. For a clock of 12 MHz, only four of the chip's clocks from edge to edge,
there is a shorter program that counts on whole bytes."""
from evals.field.heard import Piece

PIECES = [Piece("MAX7301, pins go up and down", "spi/max7301/max7301_config_and_count_4_pin_outputs.sr", {"p0": 0, "p1": 2, "p2": 1, "p3": 3}, 0, 10, {"fast": True}),
          Piece("SPI of a Banana Pi", "spi/ssi32/ssi32_bananapi_loop_test.sr", {"p0": 3, "p1": 2, "p2": 0, "p3": 1}, 0, 4.9)]


def stack(piece):
    return [("spi", {"cs": 0, "clk": 1, "mosi": 2, "miso": 3}, {})]


def said(lines, piece):
    return [(wire, int(text, 16)) for wire in ("mosi-data", "miso-data") for kind, text in lines if kind == wire]


def told(records, piece):
    return [(wire, value & 255) for wire, what in (("mosi-data", "byte"), ("miso-data", "mask")) for kind, value in records if kind == what]


def program(piece):
    if "fast" in piece.settings:
        return [(f"wait p0 0\nnext: loop 3 8\nwait p1 0\nwait p1 1\nin {pin}\nhost {kind} S\ngoto next", 1) for pin, kind in (("p2", "byte"), ("p3", "mask"))]
    wire = lambda pin, kind: f"""
idle:   wait p0 0
        set B 8
low:    sample p0               ; wait for the rise of the clock, or the end
        branch 1 idle
        sample p1
        branch 1 low
high:   sample p0
        branch 1 idle
        sample p1
        branch 0 high
        in {pin}
        sub B 1
        if B != 0 low
        host {kind} S
        set B 8
        goto low
"""
    return [(wire("p2", "byte"), 1), (wire("p3", "mask"), 1)]
