"""One WS2812B pixel. A bit is the length of a high pulse in a cell of 60 clocks: 19 for a zero, 38 for a one. All edges are on one schedule in A."""


def program():
    return [("""
        drive p0 0
        now A
        add A 2600          ; the first bit, after the reset
color:  set S 1             ; a one in front of the eight bits, to see when they are all sent. The last one read is sent first
        if B == 1 red
        if B == 2 blue
        loop 2 4
        in p4
        in p3
        goto send
red:    loop 2 4
        in p2
        in p1
        goto send
blue:   loop 2 4
        in p6
        in p5
send:   drivet p0 1 A
        if S & 1 one
        add A 19
        drivet p0 0 A
        add A 41
        goto next
one:    add A 38
        drivet p0 0 A
        add A 22
next:   shr S 1
        if S != 1 send
        add B 1
        if B < 3 color      ; the last low goes on for ever: the pixel takes it as the end
""", 1, {}), ("", 1, {}), ("", 1, {})]
