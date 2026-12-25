"""Candidate B. Load six(cpb) on Lanes(pins, groups=6, own=True).

Lane zero records RX edges as in three_uart. Each other lane owns a speed
and a private 256-word memory. It starts with one stream for both frame
lengths. The first nine centres agree. At 9.5 bits a high is both a valid
short stop and a parity bit for the long frame. The short receiver can
restart before the long stop at 10.5, so the two then need separate clocks.

In the split loop A and B hold the two deadlines plus one. Words 160/161
hold the two bit positions and parities (0 idle, 1 dead), 162/163 the
next falling edge indices, 170 a saved deadline and 171 the END flag.
Only the slowest speed has a frame longer than the 16-bit clock period.
There the short stop's cursor also bounds the search for the long stop.

Both paths only ever post exclusions. Running the common loop again
after one length dies cannot make a rejected setting live. Lane one
waits for END and all five workers before issuing the mask.
"""

from arch.firmware.three_uart import centres, collector, intervals, recorder


def stream(speed, cpb, long, data):
    me, other = ("B", "A") if long else ("A", "B")
    base = 32 * long
    state, saved = 160 + long, 162 + long
    mask = 5 + int(speed >= 3)
    shift = 5 * (speed % 3)
    times = centres(speed, cpb)
    start = intervals(data, base, times, long)
    for p, word in enumerate((16, 8) if long else (4, 2)):
        data[base + 28 + p + 64] = word << shift
    # No need to look behind a previously observed high at 9.5 bits.
    floor = "ld S 0 162\n        if A == S levelB\n        " if speed == 0 and long else ""
    # Each deadline is biased by 1 so comparing the edge and the deadline
    # gives a strict test. An idle cursor remembers an even edge count.
    return f"""
{me}:   now S
        sub S {me}
        if S >= 2048 next{me}
        ld S 0 {state}
        if S == 0 idle{me}
        if S == 1 next{me}
        sample end
        branch 0 due{me}
        edge S end
        sub S {me}
        add S 1
        if S >= 2048 next{me}
due{me}: st {other} 0 170
        get {other} 4
look{me}: {floor}if {other} & 2 hi{me}
        if {other} & 1 first{me}
        get S 3
        goto cmp{me}
first{me}: get S 0
        goto cmp{me}
hi{me}: if {other} & 1 third{me}
        get S 1
        goto cmp{me}
third{me}: get S 2
cmp{me}: sub S {me}
        if S >= 2048 level{me}
        sub {other} 1
        get S 4
        sub S {other}
        if S < 4 look{me}
level{me}: ld S 0 {state}
        if S == {base+start} start{me}
        if S >= {base+30} stop{me}
        if {other} & 1 even{me}
        xor S 1
even{me}: if S < {base+28} more{me}
        ld {other} S 64
        post {other} {mask}
more{me}: ld {other} S 0
        add {me} {other}
        add S 2
save{me}: st S 0 {state}
        ld {other} 0 170
        goto next{me}
start{me}: if {other} & 1 more{me}
        goto kill{me}
stop{me}: if {other} & 1 kill{me}
        st {other} 0 {saved}
        set S 0
        st S 0 {state}
        ld {other} 0 170
idle{me}: ld {me} 0 {saved}
        get S 4
        if S == {me} empty{me}
        if {me} & 2 second{me}
        get {me} 0
        goto arm{me}
second{me}: get {me} 2
arm{me}: add {me} {times[0] + 1}
        set S {base+start}
        st S 0 {state}
        goto {me}
empty{me}: now {me}
        goto next{me}
kill{me}: set S {(24 if long else 7) << shift}
        post S {mask}
        set S 1
        goto save{me}
next{me}:
"""


# While the two frame lengths share a start, bits 0..8 have the same
# centres. A is one clock *before* the sample. END at or before A
# leaves the prefix intact. A timeout samples RX on the next clock.
def prefix(speed, cpb, data):
    times = centres(speed, cpb)
    mask = 5 + int(speed >= 3)
    shift = 5 * (speed % 3)
    # Masks at 9.5 bits for each running parity. A low kills all three
    # short formats as well as one of the long formats.
    for i, (low, high) in enumerate(((23, 8), (15, 16))):
        data[128+i] = low << shift
        data[130+i] = high << shift
    data[132] = times[10] - times[9]
    tail = ending(speed, times)
    return f"""
        goto first              ; B starts at zero in a one-lane group
inc:    add B 1 @2              ; fall through, keeping the restart clock
first:  sample end
        branch 1 finish
        get A 4
        if A == B first
        if B & 2 other
        get A 0
        goto found
other:  get A 2
found:  add A {times[0]-1}
        waitt end 1 A start
        goto finish
start:  sample rx
        branch 0 good
        set S {31 << shift}
        post S {mask}
        goto finish
good:   set B 12
step:   ld S B 0
        add A S
        add B 2
        waitt end 1 A receive
        goto finish
receive: sample rx
        branch 0 even
        xor B 1
even:   if B < 28 step
        ld S B 64
        post S {mask}
        ld S B 0
        add A S
        sub B 28
        waitt end 1 A tail
        goto finish
tail:   sample rx
        branch 1 high
        ld S B 128
        post S {mask}
        ld S 0 132
        add A S
        waitt end 1 A last
        goto finish
last:   sample rx
        branch 1 again
        set S {24 << shift}
        post S {mask}
        goto finish
again:  sleep 3                 ; read head at stop + 5, when that edge is published
        get B 4
        if B & 1 inc
        goto first
high:   ld S B 130              ; load and post also reach the head read at +5
        post S {mask}
        get B 4
        if B & 1 up
        goto ready
up:     add B 1
{tail}
"""


def ending(speed, times):
    # A slow bit may span many edges of a faster sender. Process new
    # falls right away at these rates. For the two fastest rates the
    # next stop is within two shortest bit periods, so sample it first
    # and use the ring to replay the short start if necessary.
    mask = 5 + int(speed >= 3)
    shift = 5 * (speed % 3)
    if speed < 3:
        return """ready:  st B 0 162
        ld B 0 132
        add B A
        add B 2
        set S 62
        st S 0 161
        set S 0
        st S 0 160
        now A"""
    return f"""ready:  st B 0 162
        ld S 0 132
        add A S
        waitt end 1 A stop
        set S 1                 ; END before the long stop leaves at most
        st S 0 171              ; one short start sample to check. Skip
        st S 0 161              ; the normal split and replay it now.
        goto idleA
stop:   sample rx
        branch 0 low
        sleep 3
        get S 4
        if S & 1 upper
        goto cursor
upper:  add S 1
cursor: if S == B first
        st S 0 163
        set S 0
        goto early
low:    set S {24 << shift}
        post S {mask}
        if B & 2 slot2
        get S 0
        goto test
slot2:  get S 2
test:   add S {times[0]-1}       ; the long stop may itself be the next short start centre
        if S == A good
        set S 1
early:  st S 0 161
        set S 0
        st S 0 160
        now B
        now A
"""


def worker(speed, cpb):
    data = {}
    text = prefix(speed, cpb, data) + """
round:  sample end
        branch 0 A
        set S 1
        st S 0 171
"""
    text += stream(speed, cpb, 0, data) + stream(speed, cpb, 1, data)
    # On the slower streams we can resume exact sampling when the
    # deadlines and states coincide and there is time to arm the wait.
    text += """
        ld S 0 171
        if S != 0 finish
"""
    if speed < 3:
        text += """
        ld S 0 161
        if S == 1 alone
        if A != B round
        ld S 0 160
        if S < 14 round
        if S >= 28 round
        add S 30
        ld B 0 161
        if B != S apart
        goto together
alone:  ld S 0 160
        if S == 0 single
        if S == 1 finish
        if S < 14 round
        if S >= 28 round
        mov B S
        add B 30
together: now S
        sub S A
        add S 12
        if S < 2048 apart
        sub B 30
        sub A 2
        waitt end 1 A receive
        goto finish
apart:  mov B A
        goto round
"""
    else:
        text += """
        ld S 0 161
        if S != 1 round
        ld S 0 160
        if S == 0 single
        if S == 1 finish
        goto round
"""
    text += f"""
single: ld B 0 162
        goto first
finish: set S {1 << speed}
        post S 7
"""
    if speed == 0:
        text += "wait end 1\n" + collector(31)
    return text, 1, data


def six(cpb):
    return [recorder()] + [worker(i, cpb) for i in range(5)]
