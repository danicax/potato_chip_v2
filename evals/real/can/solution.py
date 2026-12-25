"""CAN sender, 500 kbit/s: one data frame with one byte from six pins. The chip works out CRC and stuff bits itself.

Words hold their bits in the order on the wire, the first one lowest, with a one above the last. So the CRC runs mirrored: 4CD1 is 4599 read backwards.
Shared registers: 1 the word that the CRC has not seen yet, 2 and 3 the words to send after the first, 4 the levels that were on the wire."""

ID, HEAD = 0x123, 0
for place, bit in enumerate([0, *(ID >> i & 1 for i in range(10, -1, -1)), 0, 0, 0, 1]):      # start, identifier, RTR, IDE, r0, and the one above
    HEAD |= bit << place


def program():
    return [(f"""
        set S 1
        in p6
        in p5
        in p4
        in p3
        in p2
        in p1
        shl S 6
        or S 8                  ; length 0001, two zeros, the six levels
        put S 1
        put S 2
        set A {HEAD}
crcbit: mov S A
        xor S B
        shr B 1
        shr A 1
        if S & 1 flip
        goto more
flip:   set S 0x4CD1
        xor B S
more:   if A != 1 crcbit
        get A 1
        if A == 0 ready
        set S 0
        put S 1
        goto crcbit
ready:  set S 32768
        or B S
        put B 3
        set S 65535             ; the idle wire
        set B {HEAD}
        set A 2000              ; the clock on which the frame begins
bit:    if B & 1 one
        drivet p0 0 A
        goto sent
one:    drivet p0 Z A
sent:   shr B 1
check:  add A 48
        until A
        in p0
        add A 48
        put S 4
        and S 31                ; five alike: send the opposite
        if S == 0 high
        if S == 31 low
        get S 4
        if B != 1 bit
        get B 2                 ; the next word
        get S 3
        put S 2
        set S 0
        put S 3
        get S 4
        if B != 0 bit
        drivet p0 Z A           ; delimiter
        add A 168               ; three quarters into the slot for the acknowledge
        until A
        sample p0
        sleep 30
        branch 0 heard
        host byte 1
        goto end
heard:  host byte 0
        goto end
high:   drivet p0 Z A
        get S 4
        goto check
low:    drivet p0 0 A
        get S 4
        goto check
end:    sleep 1
""", 1, {}), ("", 1, {}), ("", 1, {})]
