"""PS/2 keyboard that sends one key. It waits until the host has let the clock go for long enough, then makes eleven clock pulses."""


def program():
    return [("""
idle:   wait p0 1
        when A
        add A 2500
        waitt p0 0 A free       ; still high on that clock
        goto idle
free:   sample p2
        branch 0 letter_a
        load8 00100110          ; start bit and the first seven bits of 32 hex, lowest first. The eighth and the parity are zeros, which `shift` sends by itself
        goto send
letter_a: load8 00011100        ; the same for 1C hex
send:   loop 6 10
        shift p1 open
        sleep 799
        drive p0 0
        sleep 1599
        drive p0 Z
        sleep 899
        drive p1 Z              ; stop bit
        sleep 799
        drive p0 0
        sleep 1599
        drive p0 Z
""", 1, {}), ("", 1, {}), ("", 1, {})]
