"""Standard-mode register read with bounded clock stretching on ordinary lanes."""
from chip import asm, cosim

# On timeout stop driving both lines and report a separate 16-bit result.
# Only the host retries. It must wait for a free bus before starting again.
TIMEOUT = 257
PULSE = """
    sleep 264
    drive p0 Z
    now B
    add B 1152
    waitt p0 1 B expired
    sleep 100
    {sample}
    sleep 95
    drive p0 0 @20
"""


def transmit(bits):
    return f"""
    load8 {bits:08b}
    set A 8
send{bits}: shift p1 open
    {PULSE.format(sample='sleep 1')}
    sub A 1
    if A != 0 send{bits}
    drive p1 Z
    {PULSE.format(sample='sample p1')}
    branch 1 nack
    """


def source():
    # A conditional timeout cannot branch out of a hardware loop.
    # Use A for an explicit bit counter and B for the absolute deadline.
    return f"""
    now B
    add B 1152
    waitt p0 1 B expired
    waitt p1 1 B expired
    sleep 300
    drive p1 0
    sleep 205
    drive p0 0 @20
    {transmit(0xa4)}
    {transmit(0x1b)}
    sleep 264
    drive p0 Z
    now B
    add B 1152
    waitt p0 1 B expired
    sleep 240
    drive p1 0
    sleep 205
    drive p0 0 @20
    {transmit(0xa5)}
    set S 0
    set A 8
receive: sleep 1
    {PULSE.format(sample='in p1')}
    sub A 1
    if A != 0 receive
    {PULSE.format(sample='sleep 1')}
    goto stop
nack: set S 256
stop: drive p1 0
    sleep 264
    drive p0 Z
    now B
    add B 1152
    waitt p0 1 B expired
    sleep 205
    drive p1 Z
    now B
    add B 1152
    waitt p1 1 B expired
    host byte S
    goto done
expired: drive p0 Z
    drive p1 Z
    set S {TIMEOUT}
    host byte S
done: sleep 1
    """


def image():
    return asm.image(cosim.PINS, [source()])
