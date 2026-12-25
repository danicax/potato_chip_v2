"""Unknown UART on candidate C of tasks/T-005.md: ten receivers, each a lane that issues on every fourth clock.

A receiver owns one speed and one frame length. It waits for a start edge, then samples `rx` on the exact clock of each bit centre. Whether the number of ones is
even or odd so far is simply which of two copies of the loop it is in. It never says which settings fit. It only posts the ones it can rule out, and posts from any
number of lanes combine, so nothing has to be collected in turn. After `end` a collector lane waits for the last posts and sends the rest.

Group 0 has the two slowest speeds, group 1 the two fastest, group 2 the middle one and the collector. Shared register 0 holds the settings of speeds 0 to 2 that are
ruled out, and register 1 those of speeds 3 and 4, five bits per speed in the order 8N1 7E1 7O1 8E1 8O1.

Each receiver has a row of 32 words in its group's data memory, loaded with the program:
  0, 1     all its settings          2, 3   its odd settings, its even settings          4   address of the next line
  8 (7 for eleven bits)              clocks from a start edge to the middle of the start bit
  from there to 15, then 16          clocks from that middle to the middle of each data bit, then of the parity bit (the eighth data bit in 8N1)
  17, 18                             the same for the stop bit, twice
"""

from fractions import Fraction

RECEIVER = """
        shl B 5
        ld B B 4
        ld A B 0
        wait rx 0
armed:  when S
        add A S
        samplet rx A
        branch 1 noise          ; high in the middle of a start bit
        add B 1
even:   ld S B 0
        add S A
        samplet rx S
        add B 1
        branch 1 odd1
even1:  if B & 8 even
        ld S B 0
        add S A
        samplet rx S
        branch 0 iseven
isodd:  add B 1
iseven: sample end
        branch 1 last
        ld S B 242              ; word 2, or 3 for an odd total
        post S {reg}
        ld S B 1
        add S A
        and B 96
        ld B B 4
        ld A B 0
        samplet rx S 0          ; the middle of the stop bit, and then the next start edge
        branch 1 armed
        goto dead
odd:    ld S B 0
        add S A
        samplet rx S
        add B 1
        branch 1 even1
odd1:   if B & 8 odd
        ld S B 0
        add S A
        samplet rx S
        branch 0 isodd          ; the extra jump is on the shorter of the two paths (Codex Desktop, I-023)
        goto iseven
last:   edge A end              ; `end` has risen. Was it before the sample?
        sub A S
        shr A 15
        if A != 0 done
        ld S B 242
        post S {reg}
        goto done
noise:  mov S A
dead:   sample end
        branch 0 out
        edge A end
        sub A S
        shr A 15
        if A != 0 done
out:    ld S B 249              ; word 0 or 1
        post S {reg}
done:
"""

COLLECTOR = """
        if B < 2 work
        if B != 2 done
        wait end 1
        sleep 44                ; the slowest path from a sample to its post
        get B 1
        mov S B
        shl S 15
        get A 0
        or A S
        set S 65535
        xor A S
        shr B 1
        xor B 511
        host mask A B
        goto done
work:"""

TIMES = (12, 6, 3, 2, 1)  # bit lengths of the five speeds, in bits of the fastest


def row(speed, eleven, cpb):
    bit = (Fraction(3125, 6) if cpb == 521 else cpb) * TIMES[speed]
    centre = [int((2 * i + 1) * bit / 2 + Fraction(1, 2)) for i in range(11)]
    shift = 5 * (speed - 3 if speed > 2 else speed)
    all_, odd, even = [m << shift for m in ((24, 16, 8) if eleven else (7, 4, 2))]
    first = 7 if eleven else 8
    words = {0: all_, 1: all_, 2: odd, 3: even, 4: first, first: centre[0]}
    words.update({first + i: centre[i] - centre[0] for i in range(1, 18 - first)})
    words[18] = words[17]
    return words


def lanes(cpb):
    out = []
    for speeds, reg in (((0, 1), 0), ((3, 4), 1), ((2,), 0)):
        data = {}
        for j in range(2 * len(speeds)):
            for address, word in row(speeds[j // 2], j % 2, cpb).items():
                data[32 * j + address] = (word + 32 * j if address == 4 else word) & 0xFFFF
        text = RECEIVER.replace("{reg}", str(reg))
        out.append((text if len(speeds) == 2 else COLLECTOR + text, 4, data))
    return out
