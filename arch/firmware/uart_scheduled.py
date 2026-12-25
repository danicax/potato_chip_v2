"""Check UART receivers at their scheduled centres instead of on every edge.

The recorder publishes a ring of 64 edge clocks, even indices falling.
A receiver remembers the first edge it has not consumed. At a centre, walk
back from the newest edge until the last transition at or before the sample,
or the remembered cursor. Odd cursor means low. A good stop thus leaves a
falling edge as the next possible start, even when it is already in the ring.

B = 1..5 for ten-bit frames and 17..21 for eleven. State and fractional
units follow uart.fork. Per receiver (+B), 0 is the integer centre clock,
8 the first centre offset, 32 the state, 64 the cursor, 96 the fractional
remainder, 128 the initial remainder and 168 the period in fractional units.
The lower four bits of B give the shift. Round once at the start, then carry
the fractional part through the frame. Deadline differences are signed
modulo 65536. 160 holds the ring head, 161 the exclusive cutoff for a pass,
162 a saved cursor and 192..255 the ring. Zero-filled RAM is assumed.

As in uart.base this is a finite recorder. It must keep up with the wire
and the worker must stay within a ring of the producer.
"""

RECORDER = """
again:  wait rx 0
        now A
        sub A 1                 ; preserve a fall even if RX has already risen
        st A B 192
        add B 1
        st B 0 160
        wait rx 1
        edge A rx               ; the rise can predate this wait on a short dip
        st A B 192
        add B 1
        and B 63
        st B 0 160
        goto again
"""

WORKER = """
init:   add B 1
        set A 3584
        set S 12288
        st A B 32
        st S B 48
        mask S B
        shr S 1
        set A {fast}
        if B & 4 half
        set A {slow}
half:   st A B 168
        st A B 184
        shr A 1
        add S A
        mask A B
        sub A 1
        and A S
        st A B 128
        st A B 144
        shr S B
        st S B 8
        st S B 24
        if B != 5 init
round:  sample end
        now S
        sub S 16
        branch 0 live
        edge S end
        add S 1 @17             ; let the recorder publish edges through END
live:   st S 0 161
        set B 5
check:  ld A B 32
        if A == 0 past
        if A & 511 active
        ld A B 64               ; next unconsumed edge, always a fall here
        ld S 0 160
        if A == S reload
        ld S A 192
        ld A B 8
        add S A
        st S B 0
        ld A B 128
        st A B 96
        ld A B 32
        add A 1
        st A B 32
        ld S 0 161

active: ld A B 0
        sub A S
        shr A 15
        if A == 0 past
        ld S 0 160              ; walk backwards over edges too new for this centre
back:   ld A B 64
        if A == S found
        sub S 1
        and S 63
        st S 0 162
        ld A B 0
        ld S S 192
        sub A S
        shr A 15
        ld S 0 162
        if A != 0 back
        add S 1
        and S 63
found:  st S B 64
        ld A B 32
        if A & 496 data
        if S & 1 good
        goto kill
good:   add A 111
        if B & 16 save
        add A 16
        goto save
data:   add A 16
        if S & 1 zero
        add A 1
zero:   if A & 256 tail
save:   st A B 32
        ld S B 96
        ld A B 168
        add S A
        mask A B
        sub A 1
        and A S
        st A B 96
        shr S B
        ld A B 0
        add S A
        st S B 0
        ld S 0 161
        goto active
tail:   if A & 16 stop
        set S 11263
        if A & 1 keep
        set S 6143
keep:   and A S
        goto save
stop:   if S & 1 kill
        shr A 9
        shl A 9
        st A B 32
        if A != 0 check         ; if parity killed the last format, restore the cutoff before moving on
kill:   set A 0
        st A B 32
reload: ld S 0 161
past:   sub B 1
        if B != 0 more
        set B 21
more:   if B != 16 check
        branch 0 round
        set A 0
        set B 6
        loop 9 5
        sub B 1
        shl A 5
        ld S B 32
        shr S 9
        or A S
        ld S B 48
        shr S 9
        or A S
        st A B 128
        ld B 0 132
        shr B 1
        host mask A B
"""


def scheduled(cpb, recorder=RECORDER):
    from arch.firmware.uart import fill
    return fill([recorder, WORKER], cpb)
