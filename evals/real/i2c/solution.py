"""I2C controller, 100 kHz: one register read with a repeated START. The target may hold the clock during any low phase."""

# one clock pulse: from 20 clocks after the fall of SCL to 20 clocks after the next. `middle` happens while SCL is high
PULSE = """
        sleep 264
        drive p0 Z
        wait p0 1
        sleep 100
        {middle}
        sleep 95
        drive p0 0 @20
"""
send = lambda bits: f"""
        load8 {bits:08b}
        loop 8 8
        shift p1 open
        {PULSE.format(middle="sleep 1").strip()}
        drive p1 Z
        {PULSE.format(middle="sample p1").strip()}
"""


def program():
    return [(f"""
        sleep 300
        drive p1 0              ; START
        sleep 205
        drive p0 0 @20
        {send(0xA4)}
        branch 1 nobody
        {send(0x1B)}
        sleep 264               ; repeated START. SDA is released already
        drive p0 Z
        wait p0 1
        sleep 240
        drive p1 0
        sleep 205
        drive p0 0 @20
        {send(0xA5)}
        set S 0
        loop 7 8
        {PULSE.format(middle="in p1").strip()}
        {PULSE.format(middle="sleep 1").strip()}
        goto stop
nobody: set S 256
stop:   drive p1 0
        sleep 264
        drive p0 Z
        wait p0 1
        sleep 205
        drive p1 Z @4
        host byte S
""", 1, {}), ("", 1, {}), ("", 1, {})]
