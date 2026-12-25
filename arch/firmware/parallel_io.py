"""Independent serial lanes, or a fixed-slot 8N1 to mode-0 SPI bridge.

48 MHz, 40 clocks per UART bit, 20 clocks per SPI bit. All scheduling is
relative to received start edges. The host does not time any transaction.
"""
from arch.firmware import quick_io

# Shared by the seven-pin board and the bridge. A on return is the sampled
# stop centre in synchronized time. B is the received byte.
RECEIVE = """
listen: wait rx 1
        wait rx 0
        when A
        add A 20
        samplet rx A
        branch 1 listen
        set B 256
takebit: add A 40
        samplet rx A
        shr B 1
        branch 0 zero
        or B 256
zero:   if B & 1 last
        goto takebit
last:   shr B 1
        add A 40
        samplet rx A
        branch 0 listen
"""


def board(response=0xb4):
    """I2C target plus one SPI byte per selection and an independent UART RX."""
    if not 0 <= response <= 255:
        raise ValueError("SPI reply must fit in one byte")
    pair = f"""
        if B == 1 listen
spi:    wait cs 0
        load8 {response:08b}
        loop 4 8
        shift miso
        wait sclk 1
        in mosi
        wait sclk 0
        drive miso Z
        and S 255
        host byte S
        wait cs 1
        goto spi
""" + RECEIVE + """
        host byte B
        goto listen
"""
    return quick_io.i2c(120) + [(pair, 2, {})]


# Register layout across the three groups
#   0: stop sample clock, 1: byte, 2/3: independent clock/data ready flags
#   4: reply, 5: SPI release time, 6: reply ready
# Producer publishes flags after payload. Each consumer clears its own flag.
SERIAL = """
        if B == 0 listen
        drive tx 1
more:   get A 6
        if A == 0 more
        set B 0
        put B 6
        get B 4
        get A 5
        add A 32
        drivet tx 0 A
        set S 8
send:   add A 40
        if B & 1 high
        drivet tx 0 A
        goto sent
high:   drivet tx 1 A
sent:   shr B 1
        sub S 1
        if S != 0 send
        add A 40
        drivet tx 1 A
        goto more
""" + RECEIVE + """
        put A 0
        put B 1
        set S 1
        put S 2
        put S 3
        goto listen
"""

# A is the centre of the UART stop bit, two cycles after its pad sample.
# CS asserts at byte start + 424 clocks and rises 168 clocks later.
CLOCK = """
        drive cs 1
        drive sclk 0
more:   get A 2
        if A == 0 more
        set B 0
        put B 2
        get A 0
        add A 41
        drivet cs 0 A
        loop 4 8
        add A 10
        drivet sclk 1 A
        add A 10
        drivet sclk 0 A
        add A 8
        drivet cs 1 A
        goto more
"""


def bridge():
    """One UART command to one SPI exchange. Return its simultaneous MISO byte.

    A command can overlap the previous reply. The source must leave at
    least one extra idle bit after the stop bit. No unbounded input FIFO.
    """
    data = """
more:   get A 3
        if A == 0 more
        set B 0
        put B 3
        get A 0
        add A 44
        get B 1
        set S 0
"""
    # Unroll so that taken and untaken branches both have time to arm
    # the next edge. MOSI changes three clocks after the preceding fall.
    for i in range(8):
        data += f"""
        if B & 128 one{i}
        drivet mosi 0 A
        goto sample{i}
one{i}:  drivet mosi 1 A
sample{i}: add A 10
        until A
        in miso
        shl B 1
        add A 10
"""
    data += """
        add A 5
        drivet mosi Z A
        put S 4
        put A 5
        set B 1
        put B 6
        goto more
"""
    return [(SERIAL, 2, {}), CLOCK, data]
