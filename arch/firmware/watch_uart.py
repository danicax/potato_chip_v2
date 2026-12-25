"""A pair of one-clock holds timestamps even a single-clock RX dip.

Acknowledge only the edge written. The other slot may already be pending.
The recorder sleeps off the end of the program between redirects.
"""

from arch.firmware.uart_scheduled import scheduled


RECORDER = """
        wset 0 rx rx 0 0 hold fall
        wset 1 rx rx 1 1 hold rise
        set B 63                ; the initial high creates entry 63 and wraps the head to zero
        warm 0 1
        warm 1 1
        goto idle
fall:   wget 0 A
        goto note
rise:   wget 1 A
note:   st A B 192
        add B 1
        and B 63
        st B 0 160
        if B & 1 low
        wack 2
        goto idle
low:    wack 1
idle:
"""


def watch(cpb):
    return scheduled(cpb, RECORDER)
