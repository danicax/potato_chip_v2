"""A two-group, open-drain temperature target for S13.

The master controls byte/bit timing. The program decodes the address, pointer,
repeated START and final ACKs. Each address has its own pointer and samples.
All samples and fault choices are configured before the chip begins listening.
"""
from arch.lanes import Lanes, data_room

MONITOR = """
rise:   wait sda 1
        wait sda 0
        sample scl
        branch 0 rise
        set A 1
        put A 0
        goto rise
"""


def mcp9808(samples, *, nack=None, manufacturer=0x0054, device=0x0400):
    """One or two addresses mapped to nonempty streams of 16-bit register values.

    Raw word bits 15..13 are alarm flags and 12..0 are signed sixteenths.
    Advance once per temperature read and hold the last sample. Optional
    nack='write', 'pointer' or 'read' refuses that stage once until reload.
    """
    if not 1 <= len(samples) <= 2 or any(type(a) is not int or not 0x18 <= a <= 0x1f for a in samples):
        raise ValueError("use one or two addresses in 0x18..0x1f")
    stages = {None: 0, "write": 1, "pointer": 2, "read": 3}
    if nack not in stages:
        raise ValueError("unknown fault stage")
    if any(type(w) is not int or not 0 <= w <= 65535 for w in (manufacturer, device)):
        raise ValueError("registers are 16-bit")
    data, decode, start = {}, [], 6
    for i, (addr, words) in enumerate(sorted(samples.items())):
        words = tuple(words)
        if not words or any(type(w) is not int or not 0 <= w <= 65535 for w in words):
            raise ValueError("each address needs a stream of 16-bit words")
        data[i], data[i+2], data[i+4] = 5, start, start + len(words) - 1
        data.update(enumerate(words, start))
        start += len(words)
        decode.extend((f"set B {i}", f"if S == {256 + 2*addr} write", f"if S == {257 + 2*addr} read"))
    addresses = "\n        ".join(decode)
    text = f"""
        set A {stages[nack]}
        put A 1
idle:   get A 0
        if A == 0 idle
        wait scl 0
start:  set A 0
        put A 0
        set S 1
addr:   wait scl 1
        in sda
        wait scl 0
        get A 0
        if A != 0 start
        if S < 256 addr
        {addresses}
        goto idle
write:  get A 1
        if A == 1 refuse
        drive sda 0
        wait scl 1
        wait scl 0
        drive sda Z
        set S 1
ptr:    wait scl 1
        in sda
        wait scl 0
        get A 0
        if A != 0 start
        if S < 256 ptr
        get A 1
        if A == 2 refuse
        and S 255
        if S < 5 idle
        if S >= 8 idle
        st S B 0
        drive sda 0
        wait scl 1
        wait scl 0
        drive sda Z
        goto idle
refuse: set A 0
        put A 1
        goto idle
read:   get A 1
        if A == 3 refuse
        drive sda 0
        ld A B 0
        if A == 6 maker
        if A == 7 part
        ld A B 2
        ld S B 4
        if A >= S hold
        add A 1
        st A B 2
        sub A 1
hold:   ld S A 0
        goto send
maker:  set S {manufacturer}
        goto send
part:   set S {device}
send:   set A 32768
        set B 16
        wait scl 1
        wait scl 0
bit:    if S & A one
        drive sda 0
        goto high
one:    drive sda Z
high:   wait scl 1
        wait scl 0
        shl S 1
        sub B 1
        if B == 0 release
        if B != 8 bit
        drive sda Z
        wait scl 1
        sample sda
        wait scl 0
        branch 0 bit
        goto idle
release: drive sda Z
        goto idle
"""
    words = len(Lanes(("scl", "sda"), most=4, together=True).assemble(text))
    if start > data_room(words):
        raise ValueError("sample tables exceed the available SRAM")
    return [(text, 1, data), MONITOR]
