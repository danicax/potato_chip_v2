"""USB low speed, 1.5 Mbit/s: a computer greets a mouse or keyboard that was just plugged in. p0 D+, p1 D-.
The chip follows every change, takes out the stuffed zeros and sends its host whole bytes. Both wires low end a packet."""
from evals.field.heard import Piece

STACK = [("usb_signalling", {"dp": 0, "dm": 1}, {"signalling": "low-speed"}), ("usb_packet", {}, {"signalling": "low-speed"})]
FILE = "usb/setup/usb_reset_and_setup_lowspeed.sr"
PIECES = [Piece("the first questions", FILE, {"p0": 1, "p1": 0}, 548.5, 560), Piece("with stuffed zeros", FILE, {"p0": 1, "p1": 0}, 567.43, 576)]


def said(lines, piece):
    """The bits of each packet as bytes, the first bit lowest"""
    out, bits = [], None
    for kind, text in lines:
        if kind == "sop":
            bits = ""
        elif kind == "bit":
            bits += text
        elif kind == "eop":
            out.append([int(bits[k:k + 8][::-1], 2) for k in range(0, len(bits), 8)])
        elif kind in ("error", "sync-err", "crc5-err", "crc16-err", "packet-invalid"):
            out.append(text)
    return out


def told(records, piece):
    out = [[]]
    for kind, value in records:
        if kind == "byte":
            out[-1].append(value)
        else:
            out.append([])
    return out[:-1]


def program(piece):
    def state(here, there, level):
        """The last level of D+ was `level`. The same again is a one, a change is a zero"""
        return f"""
{here}:   add A 32
        samplet p0 A
        branch {1 - level} {here}0
        {"sample p1" if level == 0 else ""}
        {"branch 0 end" if level == 0 else ""}
        add B 1                 ; a one
        if S & 16 {here}8
        shr S 1
        or S 2048
        goto {here}
{here}8:  shr S 1
        or S 2048
        shr S 4
        host byte S
        set S 2048
        goto {here}
{here}0:  {"sample p1" if level == 1 else ""}
        {"branch 0 end" if level == 1 else ""}
        edge A p0               ; every change sets the time again
        add A 16
        if B == 6 {here}6       ; a stuffed zero
        set B 0
        if S & 16 {here}z
        shr S 1
        goto {there}
{here}z:  shr S 5
        host byte S
        set S 2048
        goto {there}
{here}6:  set B 0
        goto {there}"""
    return [(f"""
        wait p1 1
idle:   wait p0 1               ; from rest to the first zero
        when A
        add A 16
        samplet p0 A
        set S 2048              ; eight bits enter at the top of twelve
        shr S 1                 ; this first zero
        set B 0
        goto k
{state("j", "k", 0)}
{state("k", "j", 1)}
end:    host eop
        wait p1 1
        goto idle
""", 1)]
