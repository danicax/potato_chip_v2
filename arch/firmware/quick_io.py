"""Shorter I2C and USB response paths for all three T-005 candidates.

No data memory. Run the two I2C groups or the single USB group at one
instruction per clock. Unused groups have no program.
"""

from arch.firmware import i2c as target
from arch.firmware import lanes_i2c, usb_early


def i2c(cpb):
    # Same START/STOP monitor and two flags as i2c.lanes. Check for
    # the ninth bit first. Duplicate the short reset paths to avoid a
    # jump before the next SCL fall. On a repeated START we already
    # have that fall, and SDA was necessarily released.
    _, monitor = lanes_i2c.lanes(target.early(cpb))
    # The normal timeout path disarms STOP before releasing SDA. With
    # fewer than eight clocks to release, do that first and let the
    # monitor check active one clock later. Otherwise a rising edge one
    # clock after expiry produces both a timeout and a false STOP.
    release = "put B 1\n        drive sda Z"
    if cpb * 54 // 150 < 8 and cpb != 22:
        release = "drive sda Z\n        put B 1"
        monitor = monitor.replace("wait sda 1 @2", "wait sda 1 @3")      # below 22 clocks per bit, as before I-065
    if cpb == 22:
        release = "drive sda Z\n        put B 1"
        # Sample SCL two clocks earlier, right as SDA rises, and wait afterwards. A late SDA release of our own, seen only after SCL rose,
        # is then not taken for a STOP (I-065, review/assurance/STOP_PROPOSAL.md). The clocks before the branch stay the same.
        # Only 22 clocks per bit, the speed this was checked at.
        rose = "wait sda 1 @2           ; let a timeout on these same clocks be recorded first\n        sample scl"
        if monitor.count(rose) != 1:
            raise ValueError("the STOP detector of i2c.py has changed")
        monitor = monitor.replace(rose, "wait sda 1\n        sample scl @3")
    return [f"""
        goto idle
late:   set B 0
        goto over
hlate:  edge B sda
        sub B A
        add B 2046
        if B < 2048 idle
over:   {release}
        host timeout
idle:   get A 0
        if A != 1 idle
        sample scl              ; the watchdog may already have seen the first fall
        branch 0 restart
        set B 0
        put B 0
        put A 1
        load8 11111111
        set S 1
        edge A sda
        goto arm
high:   edge A scl
arm:    add A {target.LIMIT}
        waitt scl 0 A hlate
        get A 0
        if A == 1 restart
        shift sda open
low:    edge A scl
        add A {target.LIMIT}
        waitt scl 1 A late
        in sda
        if S >= 512 nine
        if S < 256 high
        load8 01111111
        if B == 2 high
        if B != 0 quiet
        if S == 421 read
        set B 1
        if S == 420 high
        set B 3
quiet:  load8 11111111
        goto high
nine:   if B == 2 report
        if B == 4 reply
        if B != 1 next
        set B 2
next:   load8 11111111
        set S 1
        goto high
report: shr S 1
        and S 255
        host byte S
        load8 11111111
        set S 1
        goto high
reply:  if S & 1 nack
        load8 10100101
        set S 1
        goto high
nack:   set B 3
        goto next
read:   set B 4
        goto high
restart: set B 0
        put B 0
        put A 1
        load8 11111111
        set S 1
        goto low
""", monitor]


# A one is the slow decision because absence of a transition requires
# the entire jitter allowance. Prepare its byte *before* that wait.
# On a zero we have time to clear the bit. In either direction of a
# crossover, confirm the rising line before reporting a zero.
FINAL_BIT = """
final:  if S == 6 normal
        shr B 2
        or B 128
        branch 1 high8
        waitt dp 1 A still8
k8:     and B 127
        host byte B
        edge A dp
        goto zero8
high8:  waitt dp 0 A one8
        edge A dp
        add A {se0}
        waitt dm 1 A eop
        and B 127
        host byte B
        edge A dm
zero8:  sample dp
        add A {guard}
        set S 0
        goto fresh
still8: waitt dm 1 A cross8
one8:   host byte B
        add S 1
fresh:  set B 256
        goto on
cross8: add A {se0}
        waitt dp 1 A eop
        goto k8
"""


def usb(cpb):
    # Every final bit now takes a separate path, including a crossover.
    first, _ = usb_early.base(cpb)[0].split("final:")
    first = first.replace("        if B & 1 last\n", "")
    se0 = cpb * 63 // 200 + 1
    return [first + FINAL_BIT.format(se0=se0, guard=cpb * 3 // 20) + usb_early.RECOVERY.format(se0=se0)]
