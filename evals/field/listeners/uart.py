"""UART in many flavours: a microcontroller, a MIDI keyboard, a flow meter on RS-485. p0.
The chip looks at the middle of the start bit, of each bit and of the stop bit, and checks the parity."""
from evals.field.heard import CLOCK, Piece, plus

HELLO = "uart/hello_world/{0}/hello_world_{0}_{1}.sr"
PIECES = [Piece("115,200 baud", HELLO.format("8n1", 115200), {"p0": 0}, 0, 4, {"baudrate": 115200}),
          Piece("921,600 baud", HELLO.format("8n1", 921600), {"p0": 0}, 0, 1, {"baudrate": 921600}),
          Piece("seven bits, even parity", HELLO.format("7e1", 115200), {"p0": 0}, 0, 7, {"baudrate": 115200, "data_bits": 7, "parity": "even"}),
          Piece("odd parity", HELLO.format("8o1", 115200), {"p0": 0}, 0, 8, {"baudrate": 115200, "parity": "odd"}),
          Piece("MIDI, a key of a keyboard", "uart/midi/rockband_wireless_keyboard_wii/midi_key1.sr", {"p0": 0}, 276, 283, {"baudrate": 31250}),
          Piece("Modbus, a flow meter", "uart/modbus_rtu/flowmeter/flowmeter_graph_tool.sr", {"p0": 2}, 3, 36, {"baudrate": 9600})]


def stack(piece):
    return [("uart", {"rx": 0}, piece.settings)]


def said(lines, piece):
    return [int(text, 16) if kind == "rx-data" else text for kind, text in lines if kind in ("rx-data", "rx-warning", "rx-break", "rx-parity-err")]


def told(records, piece):
    return [value if kind == "byte" else kind for kind, value in records]


def program(piece):
    bit, data, parity = round(CLOCK / piece.settings["baudrate"]), piece.settings.get("data_bits", 8), piece.settings.get("parity")
    count = data + bool(parity)
    check = "" if not parity else "mov B S\n" + "\n".join(f"mov A B\nshr A {n}\nxor B A" for n in (8, 4, 2, 1)) + f"\nand B 1\nif B != {int(parity == 'odd')} bad\nand S {2 ** data - 1}"
    return [(f"""
next:   wait p0 1
        wait p0 0
        when A
        {plus(bit // 2)}
        samplet p0 A
        branch 1 next           ; too short for a start bit
        set S 0
        set B {count}
bit:    {plus(bit)}
        samplet p0 A
        shr S 1
        branch 0 low
        or S {1 << count - 1}
low:    sub B 1
        if B != 0 bit
        {plus(bit)}
        samplet p0 A
        branch 0 bad            ; no stop bit
        {check}
        host byte S
        goto next
bad:    host error S
        goto next
""", 1)]
