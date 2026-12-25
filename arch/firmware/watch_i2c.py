"""I2C target with the four detector slots proposed in WATCHERS.md.

A delimiter at expiry wins by slot priority. During timeout service turn
off STOP before our release can look like one, but leave START pending if
the next transfer has already begun. On a write, strip the byte marker
before the ACK so the very next instruction after the rise can report it.
"""

PROGRAM = """
        wset 0 sda scl 0 1 edge start
        wset 1 sda scl 1 1 edge stop
        wset 2 scl scl 1 1 hold expired
        wset 3 scl scl 0 0 hold expired
        warm 0 1
        goto idle
expired: drive sda Z
        host timeout
        woff 14
        wack 14
        goto idle
stop:   host stop
        woff 14
        wack 2
        goto idle
start:  host start
        warm 2 2045             ; first count at START + 6, detect at START + 2048 + 2
        warm 3 2049
        warm 1 1
        wack 1
        set B 0
        set S 1
        load8 11111111
        wait scl 0
        warm 2 2049             ; later high phases count from the synchronised rise
        goto sample
high:   wait scl 0
        shift sda open
sample: wait scl 1
        in sda
        if S < 256 high
        if S >= 512 nine
        load8 01111111
        if B == 2 write
        if B != 0 quiet
        set B 1
        if S == 420 high
        set B 4
        if S == 421 high
        set B 3
quiet:  load8 11111111
        goto high
write:  and S 255
        wait scl 0
        shift sda open
        wait scl 1
        host byte S
        goto next
nine:   if B == 4 reply
        if B != 1 next
        set B 2
next:   load8 11111111
fresh:  set S 1
        goto high
reply:  if S & 1 nack
        load8 10100101
        goto fresh
nack:   set B 3
        goto next
idle:
"""


def watch(cpb):
    return [PROGRAM]
