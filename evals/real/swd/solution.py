"""SWD host that reads the identification of a target: 54 clock pulses. A bit of the target is read while the clock is still low, just before the pulse it belongs to."""


def program():
    return [("""
        drive p0 0 @30
        load8 10100101
        loop 3 8                ; pulses 1 to 8
        shift p1 @10
        drive p0 1 @20
        drive p0 0 @10
        drive p1 Z @10
        loop 2 4                ; 9 turns the wire round, 10 to 12 are the acknowledge
        drive p0 1 @20
        drive p0 0 @20
        set B 32768
word:   set A 32768             ; bits come in at the top. When this one is at the bottom, the next bit is the last
bit:    sample p1
        drive p0 1 @20
        drive p0 0
        if A & 1 last
        shr A 1
        branch 0 zero
        or A B
        xor S 1                 ; bit 0 of S: the number of ones is odd
zero:   sleep 10
        goto bit
last:   shr A 1
        branch 0 full
        or A B
        xor S 1
full:   add S 2                 ; the bits above count the words
        if S & 4 both
        put A 0
        sleep 8
        goto word
both:   put A 1
        sleep 8
        sample p1               ; parity, pulse 45
        drive p0 1 @20
        drive p0 0 @20
        branch 0 turn
        xor S 1
turn:   drive p0 1 @20          ; 46 turns the wire round again
        drive p0 0 @10
        drive p1 0 @10
        loop 2 8                ; 47 to 54
        drive p0 1 @20
        drive p0 0 @20
        get A 0
        host byte A
        get A 1
        host byte A
        and S 1
        host byte S
""", 1, {}), ("", 1, {}), ("", 1, {})]
