"""Synchronized digital UART traces. All times are integer core clocks."""

CLOCK = 60_000_000
BAUDS = (9600, 19200, 38400, 57600, 115200)
FORMATS = ("8N1", "7E1", "7O1", "8E1", "8O1")


def hypotheses(bauds):
    return [dict(id=f"{baud}-{fmt}", baud=baud, data=int(fmt[0]), parity=fmt[1], stop=1)
            for baud in bauds for fmt in FORMATS]


def wire(baud, fmt, values, gaps, phase=0, bauds=BAUDS):
    """One gap per byte, including final idle time. No format label in the case."""
    assert len(gaps) == len(values) and fmt in FORMATS
    data, parity = int(fmt[0]), fmt[1]
    edges = [[0, 1]]
    bits = 0

    def clock(i):
        return 16 + phase + (i*CLOCK + baud//2)//baud

    for byte, gap in zip(values, gaps):
        assert 0 <= byte < 1 << data and gap >= 0
        payload = [(byte >> i) & 1 for i in range(data)]
        frame = [0] + payload
        if parity != "N":
            frame.append((sum(payload) + int(parity == "O")) % 2)
        for bit in frame + [1]:
            if bit != edges[-1][1]:
                edges.append([clock(bits), bit])
            bits += 1
        bits += gap
    return dict(clock_hz=CLOCK, end_cycle=clock(bits)-1, hyps=hypotheses(bauds), edges=edges)


def example(gap):
    return wire(115200, "8N1", [0x41, 0x43], [gap, 1], bauds=(115200,))
