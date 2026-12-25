"""UART receiver with per-transition phase adjustment and bounded frequency tracking.

A single full-speed group listens for 8N1. It starts at 40 clocks per bit
and corrects the stored period by at most one clock at each transition.
No training byte, inter-frame timing or payload is assumed. Register 0
holds the current period estimate across frames. No other group is used.
"""


def program():
    return ["""
        set B 40
        put B 0
listen: wait rx 1
        wait rx 0
        when A
        add A 20
        samplet rx A
        branch 1 listen
        set S 256
bit:    get B 0
        add A B
        samplet rx A
        shr S 1
        branch 0 phase
        or S 256
phase:  edge B rx           ; B = phase error + 16 after the following arithmetic
        sub B A
        add B 36
        if B >= 33 tail      ; outside the current bit, no reliable correction
        add A B
        sub A 16              ; next centre is relative to the last real transition
        if B < 16 early
        if B == 16 tail
        get B 0
        if B >= 44 tail
        add B 1
        put B 0
        goto tail
early:  get B 0
        if B < 37 tail
        sub B 1
        put B 0
tail:   if S & 1 stop
        goto bit
stop:   shr S 1
        get B 0
        add A B
        samplet rx A
        branch 0 listen
        host byte S
        goto listen
"""]
