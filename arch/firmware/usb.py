"""Low-speed USB line receiver: find the packet, recover the bits, drop stuffed zeros, report bytes, a stuffing error and the end of packet.

A change of the line is a zero, and its time is the new reference. No change for one and a half bits is a one. S counts ones in a row.

B collects the byte, first bit lowest, with new bits entering at bit 8. A marker bit runs ahead of them and reaches bit 0 when eight have arrived. At the start
of a packet the marker sits higher, so that the sync pattern passes first. Its final one lands exactly where the marker is, which leaves B as for a new byte.

Both lines low is the end of a packet, but they are also both low for a moment while the line changes. So whenever D+ is low, D- must be seen high before the
bit is believed: within half a bit of a fall, or at once when a one is due.
"""

from arch.firmware.usb_early import base as early
from arch.firmware.watch_usb import watch


BASE = ["""
idle:   wait dp 1
        set B 32768
        set S 6                 ; the first change comes before the marker, so let it pass like a stuffed zero
edge:   edge A dp
        sample dp
        add A {half}
        branch 1 zero
        waitt dm 1 A eop
zero:   if S == 6 drop
        shr B 1
        if B & 1 last
drop:   set S 0
on:     add A {bit}
        branch 1 high
        waitt dp 1 A still
        goto edge
high:   waitt dp 0 A one
        goto edge
still:  waitt dm 1 A eop        ; A has passed, so this decides now
one:    add S 1
        if S == 7 error
        shr B 1
        or B 256
        if B & 1 byte
        goto on
last:   set S 0
byte:   shr B 1
        host byte B
        set B 256
        goto on
error:  host error
bad:    wait dp 0               ; ignore everything until both lines stay low for longer than a change takes
        now A
        add A {cross}
        waitt dm 1 A quiet
        goto bad
quiet:  sample dp
        branch 1 bad
eop:    wait dm 1
        host eop
        goto idle
"""]


def base(cpb):
    numbers = dict(bit=cpb, half=cpb // 2 - 2, cross=cpb // 3 + 1)
    return [text.format(**numbers) for text in BASE]


fork = base
def lanes(cpb):
    from arch.firmware import quick_io
    return quick_io.usb(cpb)
