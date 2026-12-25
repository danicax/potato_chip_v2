"""Unknown UART: which of 25 speed and format settings still fit what was seen on `rx` up to and including the clock where `end` rises?

8N1, 7E1 and 7O1 all have ten bits, and 8E1 and 8O1 have eleven. So ten receivers are enough: one per speed and frame length.
Receiver 2b + n is speed b (slowest first) and length 10 + n. Each has one state word, the same in both designs:

  bits 0-3   ones received so far. With no bits counted yet, 1 means a start bit has begun and 0 means waiting for one
  bits 4-8   bits counted, arranged so that the parity bit is number 16 and the stop bit number 17
  bits 9-13  the settings that still fit: 8N1 7E1 7O1 8E1 8O1

Bit centres are not a whole number of clocks apart at 60 MHz, and an edge exactly on a centre decides differently from one a clock later. So time is kept
in fractions of a clock: 1/2 for the slowest speed, then 1/4, 1/8, 1/16 and 1/32. That gives a whole number of units per bit, or near enough for eleven bits.
"""

from arch.firmware.uart_scheduled import scheduled
from arch.firmware.shared_uart import balanced as lanes
from arch.firmware.watch_uart import watch


def bits(cpb):
    """Units per bit for the three slowest speeds and for the two fastest."""
    bit = 3125 / 6 if cpb == 521 else cpb
    return round(24 * bit), round(32 * bit)


# Context 1 notes the time of every edge in a ring of 16 words. Context 2 takes one stretch of constant level at a time through all ten receivers.
# Data memory: 0 clocks left to the next bit centre, 16 state, 32 partial answers, 40 and up as below, 48 ring.
BASE = ["""
again:  if B & 1 high
        wait rx 0
        goto note
high:   wait rx 1 @2            ; both edges are noted two clocks after they show
note:   now A
        st A B 48
        add B 1
        and B 15
        st B 0 43
        goto again
""", """
        set A 3584              ; 8N1 7E1 7O1
        set S 12288             ; 8E1 8O1
        loop 3 5
        st A B 16
        st S B 17
        add B 2
        goto round

due:    st S 0 40               ; the centre of a bit lies in this stretch
        st A B 0
        ld S B 16
        ld A 0 44               ; odd: the line is low
        if S & 496 data
        if A & 1 low
        if S & 1 kill           ; high in the middle of a start bit
        ld S 0 40               ; still waiting for a start bit
        goto past
low:    if S & 1 good
        add S 1
        goto move
good:   add S 111
        if B & 1 move
        add S 16
        goto move
data:   add S 16
        if A & 1 zero
        add S 1
zero:   if S & 256 tail
move:   st S B 16
        set A {slow}
        if B < 6 scaled
        set A {fast}
scaled: if S & 496 more
        shr A 1                 ; from the start edge to the middle of the start bit, rounded to the nearest clock
        mov S B
        shr S 1
        mask S S
        goto plus
more:   ld S B 0
plus:   add A S
        ld S 0 40
        goto check
tail:   if S & 16 stop
        set A 11263             ; odd number of ones: 8N1 7O1 8O1 stay
        if S & 1 keep
        set A 6143              ; even: 8N1 7E1 8E1 stay
keep:   and S A
        goto move
stop:   if A & 1 kill
        shr S 9
        shl S 9
        goto idle
kill:   set S 0
idle:   st S B 16
        set A 0
        ld S 0 40
        goto put

take:   ld S B 48
        add B 1
        and B 15
        st B 0 42
stretch: ld A 0 41              ; S = where this stretch ends. Memory 41 is where it starts
        st S 0 41
        sub S A
        shl S 1
        set B 0
next:   ld A B 0
check:  if A < S due
        sub A S
put:    st A B 0
past:   add B 1
        if B & 1 next
        shl S 1
        if B != 10 next
        ret 1                   ; to `answer` if this was the last stretch
round:  sample end @9           ; so that an edge on the same clock is in the ring before we look there
        now S
        sub S 24                ; every edge older than this is in the ring
        branch 0 live
        edge S end
        add S 3
live:   ld A 0 43
        ld B 0 42
        st B 0 44
        if A != B take
        branch 1 last
        ld B 0 41               ; nothing new. Look again, but not for so long that the times overflow
        mov A S
        sub A B
        if A < 1200 round
last:   call stretch 00000000
answer: set A 0
        set B 10
        loop 9 5
        sub B 2
        shl A 5
        ld S B 16
        shr S 9
        or A S
        ld S B 17
        shr S 9
        or A S
        st A B 32
        ld B 0 38               ; speeds 3 and 4
        shr B 1
        host mask A B
"""]


# One strand per receiver. B is its number: 1 to 5 from the slowest speed to the fastest, plus 16 for eleven bits. It is also the shift that gives the units above.
# Data memory, all plus B: 0 time of the next bit centre in those units, 64 units per bit,
# 96 offset from a start edge to one bit before the middle of the start bit, 128 state. A strand that fails leaves state 0 behind.
FORK = ["""
spawn:  add B 1
        fork strand
        if B != 5 spawn
        wait end 1
        sleep 9                 ; the last bits are still being judged
        set A 0
        set B 6
        loop 9 5
        sub B 1
        shl A 5
        ld S B 128
        shr S 9
        or A S
        ld S B 144
        shr S 9
        or A S
        st A B 0
        ld B 0 4                ; speeds 3 and 4
        shr B 1
        host mask A B
        die

strand: fork ten
        add B 16
ten:    set A {fast}
        if B & 4 rate
        set A {slow}
rate:   st A B 64
        mask S B                ; half a bit back, and half a clock on to round to the nearest
        shr S 1
        shr A 1
        sub S A
        st S B 96
        set S 3584              ; 8N1 7E1 7O1
        if B < 16 fresh
        set S 12288             ; 8E1 8O1
fresh:  st S B 128
idle:   expect end 0
        sample rx
        change rx               ; on the very next clock, so that no start bit is missed however short it is
        now S
        sub S 7                 ; the time it takes to get from `until` to the sample
        shl S B
        ld A B 96
        add S A
step:   ld A B 64
        add S A
        st S B 0
        now A
        shl A B
        sub S A
        shr S B
        now A
        add A S
        ld S B 128
        if S & 256 stop
        until A
        expect end 0            ; a centre after `end` does not count
        sample rx
        if S & 496 data
        branch 1 dead           ; high in the middle of a start bit
        add S 112
        if B & 16 save
        add S 16
        goto save
data:   add S 16
        branch 0 zero
        add S 1
zero:   if S & 256 parity
save:   st S B 128
        ld S B 0
        goto step
parity: set A 11263             ; odd number of ones: 8N1 7O1 8O1 stay
        if S & 1 keep
        set A 6143              ; even: 8N1 7E1 8E1 stay
keep:   and S A
        goto save
stop:   shr S 9
        shl S 9
        st S B 128
        sub A 1
        until A
        fork idle               ; one strand looks for the next start bit while this one judges the stop bit
        expect end 0
        sample rx
        branch 1 good
dead:   set S 0                 ; the other strand carries on, but with no settings left it cannot matter
        st S B 128
good:   die
"""]


def base(cpb):
    return fill(BASE, cpb)


def fork(cpb):
    return fill(FORK, cpb)


def fill(program, cpb):
    slow, fast = bits(cpb)
    return [text.replace("{slow}", str(slow)).replace("{fast}", str(fast)) for text in program]
