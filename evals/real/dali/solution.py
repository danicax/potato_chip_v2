"""DALI controller: one forward frame in Manchester code. Every edge is on one grid of 20,000 clocks that A counts. Words hold their bits in the order on the wire, the first one lowest, and a one above."""


def program():
    return [("""
        sleep 8
        set S 1
        in p6
        in p5
        in p4
        in p3
        in p2
        in p1
        shl S 2                 ; two zeros, then the six levels
        put S 0
        set S 0x2A1             ; start bit, 0A hex
        set B 20000
        set A 1000
bit:    if S & 1 one
        drivet p0 Z A
        add A B
        drivet p0 0 A
        goto half
one:    drivet p0 0 A
        add A B
        drivet p0 Z A
half:   add A B
        shr S 1
        if S != 1 bit
        get S 0                 ; the second word, and after it nothing
        if S == 0 end
        set B 0
        put B 0
        set B 20000
        goto bit
end:    drivet p0 Z A
""", 1, {}), ("", 1, {}), ("", 1, {})]
