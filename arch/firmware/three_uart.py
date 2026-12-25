"""Candidate A. Load three(cpb) on Lanes(pins, own=True).

One lane records edges and two scan the five speeds, one per frame length.
Each scanner has a private 256-word RAM. The recorder uses none. The same
recorder, timing tables and result packing also work for candidate B.

Shared registers 0..3 are a ring of RX edge clocks. Register 4 counts
published edges, so an odd count means RX is low. A scanner walks back
past edges strictly later than the sample. A valid stop leaves an even
count pointing to the next fall, including one only a clock later.
Registers 5 and 6 accumulate exclusions for speeds 0..2 and 3..4. Each
worker posts its completion bit to 7 after processing the inclusive END.

Like T-004's software recorder this has finite bandwidth. It must rearm
between transitions and a reader must not fall more than four edges behind.
The wait timestamp preserves an isolated one-clock pulse. An arbitrary
burst of glitches need not be captured.
"""

from fractions import Fraction

from arch.firmware.lanes_uart import TIMES


def centres(speed, cpb):
    bit = (Fraction(3125, 6) if cpb == 521 else cpb) * TIMES[speed]
    return [int((2 * i + 1) * bit / 2 + Fraction(1, 2)) for i in range(11)]


def intervals(data, base, times, eleven):
    """Index by bit position and running parity, with parity in bit 0.

    The last parity sample always uses 28/29 and the stop uses 30/31.
    Round absolute centres first, then difference them to avoid drift.
    """
    start = 12 - 2 * eleven
    for i in range(9 + eleven):
        at = base + start + 2 * i
        data[at] = data[at + 1] = times[i + 1] - times[i]
    return start


def recorder():
    return "again:\n" + "".join(f"""
        wait rx {i % 2}
        when A
        put A {i}
        add B 1
        put B 4
""" for i in range(4)) + "goto again"


# Each receiver keeps the clock of its next sample, a state, and, while
# waiting for a fall, the number of the first edge after its stop. Every
# scan checks against a fresh cutoff. Only due samples need a history read.
SCAN = """
round:  sample end
        now A
        sub A 9
        branch 0 scan
        edge A end
        add A 1 @9
scan:   st A 0 242
"""


def receiver(i, eleven, cpb, data):
    # 200+i is idle (0), dead (1) or the table index with bit 8 set
    # for the start sample. 210+i holds a deadline or an idle cursor.
    # 220+i bounds the search at the last sample even across timer wrap.
    times = centres(i, cpb)
    base = 32 * i
    start = intervals(data, base, times, eleven)
    shift = 5 * (i % 3)
    for n, mask in enumerate((24, 16, 8) if eleven else (7, 4, 2)):
        data[base + n] = mask << shift
    # Only the slowest rate can schedule a centre over 4094 clocks
    # ahead. For the others, keep the difference and undo the subtract.
    check = (f"shr S 15\n        if S == 0 next{i}\n        ld S 0 {210+i}" if i == 0
             else f"if S < 4095 next{i}\n        add S A")
    return f"""
rx{i}:  ld B 0 {200+i}
        if B == 0 arm{i}
        if B == 1 next{i}
due{i}: ld S 0 {210+i}
        sub S A
        {check}
        st B 0 240
        ld A 0 {220+i}
        call advance 00000000
        st B 0 {200+i}
        st S 0 {210+i}
        ld A 0 244
        st A 0 {220+i}
        ld A 0 242
        if B >= 2 due{i}
        if B == 1 next{i}
arm{i}: get S 4
        ld B 0 {210+i}
        if S == B next{i}
        if B & 2 slot{i}
        get S 0
        goto fall{i}
slot{i}: get S 2
fall{i}: add B 1
        st B 0 {220+i}
        set B {base + start + 256}
        st B 0 {200+i}
        add S {times[0]}
        st S 0 {210+i}
        goto due{i}
next{i}:
"""


def advance():
    def post(label):
        return f"""if B >= 96 upper{label}
        post A 5
        goto out{label}
upper{label}: post A 6
out{label}:"""

    # Bound the search once, at the previous sample or four edges ago,
    # whichever is newer. With no new edge we already know the level.
    # At stop this recovers the index of the first fall strictly after it.
    return f"""
advance:
        st S 0 245
        get B 4
        if B == A level
        sub B A
        if B < 5 cursor
        add A B
        sub A 4
        set B 4
cursor: add B A
        st A 0 247
        add S 1
look:   if B & 2 hi
        if B & 1 first
        get A 3
        goto cmp
first:  get A 0
        goto cmp
hi:     if B & 1 third
        get A 1
        goto cmp
third:  get A 2
cmp:    sub A S
        if A >= 2048 level       ; only a recent edge after S-1 is too new
        sub B 1
        ld A 0 247
        if B != A look
level:  st B 0 244
        and B 1
        mov A B
        ld B 0 240
        if B & 256 startbit
        mov S B
        and S 30
        if S == 30 stop
        xor B 1
        xor B A
        if S != 28 more
        ld A B 229              ; 28/29 + 229 modulo 256 selects mask 1/2
        {post('parity')}
more:   ld A B 0
        ld S 0 245
        add S A
        add B 2
back:   branch 1 one
        ret 0
one:    ret 1
startbit:
        sub B 256
        if A == 1 more
        goto kill
stop:   if A == 1 kill
        set B 0
        ld S 0 244
        goto back
kill:   and B 224
        ld A B 0
        {post('all')}
        set B 1
        goto back
"""


def worker(eleven, cpb):
    data = {}
    text = SCAN
    for speed in range(5):
        text += receiver(speed, eleven, cpb, data)
    text += f"""
        branch 0 round
        set A {1 << eleven}
        post A 7
"""
    if not eleven:
        text += collector(3)
    text += "goto done\n" + advance() + "\ndone:"
    return text, 1, data


def collector(ready):
    # Shift the 15+10 exclusions into the host's 16+9 split and invert.
    return f"""
collect: get S 7
        if S != {ready} collect
        get B 6
        mov S B
        shl S 15
        get A 5
        or A S
        set S 65535
        xor A S
        shr B 1
        xor B 511
        host mask A B
"""


def three(cpb):
    return [recorder(), worker(0, cpb), worker(1, cpb)]
