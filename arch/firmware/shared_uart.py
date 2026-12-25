"""The UART program we use, by Codex Desktop: candidate C with one memory per group for instructions and data. 56 clocks per bit.
lanes_uart.py describes the idea and the data tables, and holds the earlier version for a chip with separate memories.

Pass balanced(cpb) to the standard image encoder, or at(hz, baud) for a real chip. At 48 MHz (D-032) and 115,200 baud a bit has 416 2/3 clocks, and rounding that to 417 decides some frames wrongly. Configuration only, no test
generator, simulator or host assistance is required by this program.
"""
from fractions import Fraction
from arch.firmware.lanes_uart import COLLECTOR, TIMES, row

HZ=60_000_000


def timing(data,base,speed,eleven,cpb,hz):
    # The link is programmed in integer baud. Round the complete sample offset,
    # not each successive bit. The nominal link uses 115200 baud and its divisors.
    multiple=TIMES[speed]
    rate=115200//multiple if cpb==521 else round(Fraction(hz,cpb*multiple))
    mid=[((2*i+1)*hz+rate)//(2*rate) for i in range(11)]
    first=7 if eleven else 8
    data[base+first]=mid[0]&65535
    for addr in range(first+1,18):
        data[base+addr]=(mid[addr-first]-mid[0])&65535
    data[base+18]=data[base+17]


def restart(parity,reg):
    # At this point B = row + 16. Offsets wrap at 256. Use the row's
    # existing word 4 to return directly to the first sample of the next frame.
    return f"""is{parity}: sample end
        branch 1 last{parity}
        ld S B {242+(parity=='odd')}
        post S {reg}
        ld S B 1
        add S A
        ld B B 244
        ld A B 0
        samplet rx S 0
        branch 1 armed
        goto dead
"""


def finish(parity,reg):
    return f"""last{parity}: edge A end
        sub A S
        shr A 15
        if A != 0 done
        ld S B {242+(parity=='odd')}
        post S {reg}
        goto done
"""


START="""
        shl B 5
        ld B B 4
        ld A B 0
        wait rx 0
armed:  when S
        add A S
        samplet rx A
        branch 1 noise
        add B 1
"""


def sample(parity,other):
    # A zero last bit leaves the running parity unchanged. A one falls
    # through to the other handler. Neither path needs an extra increment.
    return f"""{parity}: ld S B 0
        add S A
        samplet rx S
        add B 1
        branch 1 {other}1
{parity}1: if B & 8 {parity}
        ld S B 0
        add S A
        samplet rx S
        branch 0 is{parity}
"""


def receiver(reg):
    return (START + sample("even","odd") + restart("odd",reg)
            + sample("odd","even") + restart("even",reg)
            + finish("odd",reg) + finish("even",reg) + f"""noise:  mov S A
dead:   sample end
        branch 0 out
        edge A end
        sub A S
        shr A 15
        if A != 0 done
out:    ld S B 249
        post S {reg}
done:
""")


def at(hz,baud=115200):
    """The receiver for a chip that runs at hz. baud is the fastest of the five speeds."""
    return balanced(Fraction(hz,baud),hz)


def balanced(cpb,hz=None):
    hz=hz or HZ
    result=[]
    for speeds,reg in (((0,1),0),((3,4),1),((2,),0)):
        data={}
        for j in range(2*len(speeds)):
            speed=speeds[j//2]
            base=32*j
            for address,word in row(speed,j%2,cpb).items():
                data[base+address]=(word+base if address==4 else word)&65535
            timing(data,base,speed,j%2,cpb,hz)
        text=receiver(reg)
        result.append((text if len(speeds)==2 else COLLECTOR+text,4,data))
    return result
