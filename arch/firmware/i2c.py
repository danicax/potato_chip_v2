"""I2C target at 0x52 that survives STOP, repeated START or a stuck clock anywhere. Reads return 0xA5.

Each SCL cycle is one pass of the same loop: on the fall, send the next bit of a prepared pattern (1 means let go); on the rise, read SDA. A byte is eight
passes and the acknowledge is a ninth. S starts at 1, so S >= 256 after eight bits and S >= 512 after nine.
B is the state: 0 address, 1 write address accepted, 2 writing, 3 ignoring, 4 reading.
"""

from arch.firmware import lanes_i2c
from arch.firmware.watch_i2c import watch


LIMIT = 2047  # the pin is seen two clocks late, and an edge on the last allowed clock still counts

AFTER_BIT = """
        in sda
        if S < 256 high
        if S >= 512 nine
        load8 01111111          ; acknowledge
        if B == 2 high
        if B != 0 quiet
        set B 1
        if S == 420 high        ; 0x52 write
        set B 4
        if S == 421 high        ; 0x52 read
        set B 3
quiet:  load8 11111111
        goto high
nine:   if B == 4 reply
        if B == 2 report
        if B != 1 next
        set B 2
next:   load8 11111111
fresh:  set S 1
        goto high
report: shr S 1
        and S 255
        host byte S
        goto next
reply:  if S & 1 nack
        load8 10100101
        goto fresh
nack:   set B 3
        goto next
"""

# Base needs a second context, because one context cannot wait for SCL and SDA together.
# Data memory word 0: 1 START not yet handled. Word 1: 1 while a message is in progress, so that our own release of SDA after a timeout is not taken for a STOP.
# When SCL has been high for too long, the time of the last SDA edge decides between STOP or START (even one on the very last clock) and a real timeout.
BASE = [f"""
        goto idle
late:   set B 0
        goto over
hlate:  edge B sda              ; A is 2047 clocks after SCL rose
        sub B A
        add B 2046
        if B < 2048 idle        ; SDA moved while SCL was high, so the other context is reporting it
over:   st B 0 1                ; anything but 1. B is 0 or at least 2048 here
        drive sda Z
        host timeout
idle:   ld A 0 0
        if A != 1 idle
start:  set B 0
        st B 0 0
        st A 0 1
        load8 11111111
        set S 1
        edge A sda
        goto arm
high:   edge A scl
arm:    add A {LIMIT}
        waitt scl 0 A hlate
        ld A 0 0
        if A == 1 start
        shift sda open
        edge A scl
        add A {LIMIT}
        waitt scl 1 A late
""" + AFTER_BIT, """
fell:   wait sda 0
        sample scl
        branch 0 rose
        set A 1
        st A 0 0
        host start
rose:   wait sda 1 @2           ; let a timeout on these same clocks be recorded first
        sample scl
        branch 0 fell
        ld A 0 1
        if A != 1 fell
        set A 0
        st A 0 1
        host stop
        goto fell
"""]

FORK = [f"""
        goto idle
hlate:  sleep 2                 ; a STOP or START on the last clock is still on its way to the other strand
        commit
        drive sda Z
        host timeout
        sample sda
        branch 1 armed
        edge B sda              ; SDA is low. If it fell just now, that was a START after the timeout
        sub B A
        add B 4
        if B >= 64 idle
        sample sda
        branch 1 armed
        goto start
late:   drive sda Z
        host timeout
idle:   wait sda 1
armed:  wait sda 0
        sample scl
        branch 0 idle
start:  host start
        set B 0
        load8 11111111
        set S 1
        sample sda
        edge A sda
        goto arm
delim:  change sda              ; the second strand, alive only while SCL is high
        commit
        sample sda
        branch 0 start
        host stop
        goto idle
high:   edge A scl
arm:    add A {LIMIT}
        fork delim
        waitt scl 0 A hlate
        commit
        shift sda open
        edge A scl
        add A {LIMIT}
        waitt scl 1 A late
""" + AFTER_BIT]


def base(cpb):
    return BASE


def fork(cpb):
    return FORK


def early(cpb):
    """Same base program and size. Report a write before testing for a read
    and report STOP as soon as the active flag is known, before clearing it.
    """
    transfer, delimiters = base(cpb)
    return [transfer.replace("nine:   if B == 4 reply\n        if B == 2 report",
                             "nine:   if B == 2 report\n        if B == 4 reply"),
            delimiters.replace("        set A 0\n        st A 0 1\n        host stop",
                               "        host stop\n        set A 0\n        st A 0 1")]


def lanes(cpb):
    from arch.firmware import quick_io      # it imports this module
    return quick_io.i2c(cpb)
