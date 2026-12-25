"""DMX512 sender: one packet with a start code and 1, 8, 24 or 512 slots. A holds the clock of the next bit and only ever grows by whole bits, so even the last of 5,643 bits is exact.

Shared registers: 0 how many slots are left, 1 the value of the next one."""


def program():
    return [("""
        drive p0 1 @8
        in p1
        in p2
        ld A S 0                ; how many slots, from the table
        put A 0
        set S 0
        in p3
        in p4
        in p5
        in p6
        mov B S
        shl B 4
        or S B                  ; the same value in both halves
        put S 1
        set A 400
        drivet p0 0 A           ; break
        add A 4000
        add A 1000
        drivet p0 1 A           ; mark after it
        add A 800
        set B 0                 ; the start code
slot:   mov S B
        shl S 1                 ; a zero in front: the start bit
        or S 0xE00              ; two ones behind, and one more to see the end
bit:    if S & 1 one
        drivet p0 0 A
        goto sent
one:    drivet p0 1 A
sent:   add A 192
        shr S 1
        if S != 1 bit
        get S 0
        if S == 0 end
        sub S 1
        put S 0
        get B 1
        mov S B
        add S 1
        and S 255
        put S 1
        goto slot
end:    sleep 1
""", 1, {0: 1, 1: 8, 2: 24, 3: 512}), ("", 1, {}), ("", 1, {})]
