"""Earlier USB decisions, also usable on plain Machine.

A transition can be late by 95 ns and SE0 by 100 ns. Start the guard
at the *rising* line of a crossover, so the phase reference can be late
but never early. At the deadline, both lines low could still be a
crossover. Wait for the opposite line to rise or for sustained SE0.

B and S follow usb.base's byte marker and run count. With the marker
at bit 1 and no stuffing due, take a short path to the host for bit 8.
"""

DECODER = """
idle:   set B 32768
        set S 6
rise:   wait dp 1
k:      edge A dp
        sample dp
        goto zero
high:   waitt dp 0 A one
j:      {fall}
        edge A dm
        sample dp
zero:   add A {guard}
        if S == 6 drop
        shr B 1
        if B & 1 last
drop:   set S 0
on:     add A {bit}
        if B & 2 final
normal: branch 1 high
        waitt dp 1 A still
        goto k
still:  waitt dm 1 A {cross}
one:    if S == 6 error
        add S 1
        shr B 1
        or B 256
        goto on
final:  if S == 6 normal
        branch 1 high8
        waitt dp 1 A still8
        goto k
high8:  waitt dp 0 A one8
        goto j
still8: waitt dm 1 A {cross}
one8:   shr B 2
        or B 128
        host byte B
        add S 1
        goto fresh
last:   set S 0
        shr B 1
        host byte B
fresh:  set B 256
        goto on
"""

RECOVERY = """
cross:  add A {se0}
        waitt dp 1 A eop
        goto k
error:  host error
bad:    wait dp 0
        now A
        add A {se0}
        waitt dm 1 A quiet
        goto bad
quiet:  sample dp
        branch 1 bad
eop:    wait dm 1
        host eop
        goto idle
"""


def base(cpb):
    se0 = cpb * 63 // 200 + 1
    fall = f"""edge A dp
        add A {se0}
        waitt dm 1 A eop"""
    return [DECODER.format(bit=cpb, guard=cpb * 3 // 20, fall=fall, cross="cross") + RECOVERY.format(se0=se0)]
