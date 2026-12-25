"""SPI controller, mode 0: the command 9F, then three bytes of identification. Half a cycle is 16 clocks, a little more between two bytes."""


def program():
    return [("""
        drive p0 1
        drive p1 0
        drive p2 0 @64
        drive p0 0 @7
        load8 10011111
        loop 3 8
        shift p2 @8
        drive p1 1 @16
        drive p1 0 @8
byte:   loop 3 8
        drive p1 1 @8
        in p3 @8
        drive p1 0 @16
        and S 255
        host byte S
        add B 1
        if B < 3 byte
        drive p0 1
""", 1, {}), ("", 1, {}), ("", 1, {})]
