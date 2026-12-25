"""NEC remote control with its 38 kHz carrier. One period is 1,260 clocks, 400 of them with light. Waits that are longer than the 16-bit clock are loops of `sleep`."""

burst = lambda periods: f"""
        loop 4 {periods}
        drive p0 1
        sleep 399
        drive p0 0
        sleep 859
"""


def program():
    return [(f"""
        drive p0 0 @20
        in p2
        in p3
        in p4
        in p5
        in p6
        mov B S                 ; the command, and its complement above it
        xor B 255
        shl B 8
        or S B
        put S 0
        sample p1
        {burst(256)}
        {burst(87)}
        branch 1 again
        loop 1 52
        sleep 4096
        sleep 2820
        set A 0xCB34            ; the address 34 hex and its complement
word:   set B 16
bit:    {burst(21).strip()}
        loop 1 6
        sleep 4096
        sleep 2955
        if A & 1 one
next:   shr A 1
        sub B 1
        if B != 0 bit
        get A 0                 ; the second word, and after it nothing
        set S 0
        put S 0
        if A != 0 word
        goto last
one:    loop 1 13
        sleep 4096
        sleep 750
        goto next
again:  loop 1 26
        sleep 4096
        sleep 1320
last:   {burst(21).strip()}
""", 1, {}), ("", 1, {}), ("", 1, {})]
