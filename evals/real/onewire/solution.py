"""1-Wire controller: reset, presence, Read ROM, eight bytes with their check. Slots are about 3,360 clocks long."""


def program():
    return [("""
        sleep 100
        drive p0 0              ; reset, 24,576 clocks
        loop 1 6
        sleep 4096
        drive p0 Z
        sleep 3240
        sample p0               ; a device pulls low now
        loop 1 5
        sleep 4096
        branch 0 there
        host byte 2
        goto end
there:  load8 11001100          ; 33 hex, lowest bit first
        loop 6 8
        drive p0 0
        sleep 299
        shift p0 open           ; a one lets go, a zero stays low
        sleep 2699
        drive p0 Z
        sleep 359
        set S 8                 ; bytes to come. B is the check
newbyte: set A 256              ; bits come in above and move down. When this one reaches bit 0, the byte is complete
bit:    drive p0 0
        sleep 99
        drive p0 Z
        sleep 570
        sample p0
        branch 0 zero
        or A 512
        xor B 1
zero:   shr A 1
        if B & 1 odd
        shr B 1
        goto counted
odd:    shr B 1
        xor B 140
counted: if A & 1 full
        sleep 2680
        goto bit
full:   shr A 1
        host byte A
        sleep 2670
        sub S 1
        if S != 0 newbyte
        if B == 0 right         ; over all 64 bits, the check included, a right one leaves 0
        host byte 1
        goto end
right:  host byte 0
end:    sleep 1
""", 1, {}), ("", 1, {}), ("", 1, {})]
