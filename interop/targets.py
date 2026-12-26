"""Externally clocked targets. The peer never supplies the answer."""
import random
from .rig import (bits, check, decode, image, quiet, records_of, reject, run, summary, values)

HZ = 48_000_000


def token(header,arg):
    # Polynomial division over the whole message, independent of the lane's
    # fixed-prefix remainder and linear response correction.
    prefix = header<<32 | arg
    dividend = prefix<<7
    while dividend.bit_length()>=8:
        dividend ^= 0x89 << (dividend.bit_length()-8)
    return prefix<<8 | dividend<<1 | 1


def sd_peer(commands,half=60,offset=180,rng=None):
    stimuli = bytearray([1])*offset
    windows = []
    def cell(data):
        if rng:
            period = rng.randrange(120,201)
            low = rng.randrange(45,period-44)
            high = period-low
        else:
            low = high = half
        stimuli.extend(bytes([data])*low+bytes([data|2])*high)
    for command in commands:
        for b in bits(command,48):
            cell(b)
        for _ in range(3):
            cell(1)
        begin = len(stimuli)
        for _ in range(48):
            cell(1)
        windows.append((begin,len(stimuli)))
        stimuli.extend(bytes([1])*(rng.randint(111,378) if rng else 4*half))
    return bytes(stimuli),windows


def sd_pins(inputs,windows,half,answers,out,enable):
    """Grade full command ownership, setup, hold, release and all response bits."""
    check(len(windows)==len(answers),"SD response count")
    expected = bytearray(len(inputs))
    for (start,end),answer in zip(windows,answers):
        if answer is None:
            continue
        expected[start+5:end+4] = bytes([1])*(end-start-1)
        # Derive captures from the real clock, including the irregular-duty run.
        edges = [t for t in range(start,end) if inputs[t]&2 and not inputs[t-1]&2]
        check(len(edges)==48,"SD response clocks")
        if half:
            check(edges==list(range(start+half,end,2*half)),"SD clock period")
        for edge,bit in zip(edges,bits(answer,48)):
            check(out[edge-4:edge+5]==bytes([bit])*9,"SD response bit or setup/hold")
    check(enable==expected,"SD CMD ownership or release")
    # Idle wire is pulled high. Only the card may drive during a response.
    return bytes((o&e)|(i&~e) for o,e,i in zip(out,enable,inputs))


def sd_decode(pads,patterns):
    ann = decode("sdcard_sd",pads,HZ,{"cmd":0,"clk":1})
    check(len(values(ann,"cmd8"))==len(values(ann,"response_r7"))==len(patterns),"SD token count")
    check(values(ann,"field-transmission")==["Transmission: host","Transmission: card"]*len(patterns),
          "SD direction")
    check(values(ann,"field-arg")==[f"Argument: 0x{256+x:08x}" for x in patterns for _ in range(2)],
          "SD echo")
    check(values(ann,"field-crc")==[f"CRC: 0x{token(h,256+x)>>1&127:x}"
                                   for x in patterns for h in (0x48,8)],"SD decoded CRC")


def sdcard_sd():
    program = image("sdcard_sd",["cmd","clk"],"ZZ")
    check(token(0x48,0x1aa)==0x48000001aa87 and token(8,0x1aa)==0x08000001aa13,"SD golden CRC")
    controls = []
    seed = 20261226
    rng = random.Random(seed)
    shuffled = list(range(256))
    rng.shuffle(shuffled)
    for half,patterns in ((60,range(256)),(120,[0xaa,0,255,85]),(None,shuffled)):
        inputs,windows = sd_peer([token(0x48,256+x) for x in patterns],half,
                                 offset=180 if half else 151,rng=None if half else rng)
        answers = [token(8,256+x) for x in patterns]
        out,oe,host = run("sdcard_sd",program,inputs,HZ,save=half==120)
        check(records_of(host)==[(1,x) for x in patterns],"SD received pattern")
        pads = sd_pins(inputs,windows,half,answers,out,oe)
        sd_decode(pads,patterns)
        if half==120:
            bad = bytearray(oe)
            bad[windows[0][0]-half] = 1
            reject(lambda: sd_pins(inputs,windows,half,answers,out,bad),"SD CMD ownership or release")
            controls.append("drive during turnaround")
            bad = bytearray(pads)
            bad[windows[0][0]+81*half] ^= 1
            reject(lambda: sd_decode(bad,patterns),"SD decoded CRC")
            controls.append("corrupt R7 CRC")
    valid = token(0x48,0x1aa)
    for bad,reason in ((valid^2,"bad CRC"),(valid^1,"bad end"),(token(0x48,0x2aa),"wrong voltage"),
                       (token(0x49,0x1aa),"wrong index"),(token(8,0x1aa),"wrong sender")):
        inputs,w = sd_peer([bad,valid])
        out,oe,host = run("sdcard_sd",program,inputs,HZ)
        sd_pins(inputs,w,60,[None,token(8,0x1aa)],out,oe)
        check(records_of(host)==[(5,1),(1,170)],"SD invalid command recovery")
        controls.append(reason)
    # Stop the clock mid-request or mid-response. Require a bounded release
    # and a new valid response on the same boot.
    full,w = sd_peer([valid])
    for cut,reason in ((180+21*120,"stopped request"),(w[0][0]+8*120,"stopped reply")):
        prefix = full[:cut]+bytes([1])*1500
        incoming = prefix+full
        out,oe,host = run("sdcard_sd",program,incoming,HZ)
        quiet(oe[cut+1205:len(prefix)])
        sd_pins(full,w,60,[token(8,0x1aa)],out[len(prefix):],oe[len(prefix):])
        check(records_of(host)==([(1,170)] if cut>w[0][0] else [])+[(4,1),(1,170)],"SD stopped clock")
        controls.append(reason)
    return summary(program,516,controls,patterns=256,clock_hz=[400000,200000],gap_clocks=3,
                   varying_clock=dict(seed=seed,messages=256,min_phase_ticks=45,period_ticks=[120,200]))


class MemoryPeer:
    def __init__(self,half=32):
        self.half = half
        self.pins = bytearray([8])*64
        self.reads = []
        self.commands = []
        self.host = []

    def exchange(self,op,addr,data=0,leading=0,count=16):
        h = self.half
        self.pins.extend(bytes([9])*h)
        packet = [0]*leading+[1]+bits(op,2)+bits(addr,6)
        if op in (1,2):
            packet.extend(bits(data if op==1 else 0,16)[:count])
        for bit in packet:
            self.pins.extend(bytes([9|bit<<2])*h+bytes([11|bit<<2])*h)
        self.pins.extend(bytes([9])*h)
        if op==2:
            first = len(self.pins)-2*count*h-2*h
            self.reads.append((first,len(self.pins),data,count))
            self.host.append((1,addr,data))
        self.pins.extend(bytes([8])*80)
        self.commands.append((op,addr,data))


def memory_pins(peer,out,enable):
    check(all(x in (0,8) for x in enable),"Microwire direction")
    last = 0
    for first,end,data,count in peer.reads:
        quiet(enable[last:first])
        # The card drives a dummy zero after A0, then 16 bits on rising SK.
        for i,bit in enumerate([0]+bits(data,16)[:count]):
            sample = first+peer.half*(2*i+1)
            check(enable[sample-4:sample+5]==bytes([8])*9 and
                  all((x>>3&1)==bit for x in out[sample-4:sample+5]),"Microwire read or dummy")
        check(all(enable[first+peer.half-4:end]),"dropped Microwire drive")
        last = end+12
    quiet(enable[last:])
    return bytes((a&m)|(s&~m) for a,m,s in zip(out,enable,peer.pins))


def memory_decode(pads,commands):
    channels = {"cs":0,"sk":1,"si":2,"so":3}
    ann = decode("microwire",pads,HZ,channels,upper=("eeprom93xx",{},{"addresssize":6}))
    expected = []
    for op,addr,x in commands:
        if op==0:
            expected.append(("si-data","Write enable" if addr==48 else "Write disable"))
        else:
            expected.extend([("si-data","Read word" if op==2 else "Write word"),
                             ("si-data",f"Address: 0x{addr:04x}"),
                             ("so-data" if op==2 else "si-data",f"Data: 0x{x:04x}")])
    check(ann==expected,"93xx decoded command or word")


def microwire():
    program = image("microwire",["cs","sk","si","so"],"ZZZZ",range(64))
    peer = MemoryPeer()
    peer.exchange(0,48)
    data = [(x*0x9e37+0xa55a)&65535 for x in range(64)]
    for addr,x in enumerate(data):
        peer.exchange(1,addr,x)
        peer.host.append((3,addr,x))
    peer.exchange(0,0)
    peer.exchange(1,63,data[63]^65535)
    peer.host.append((5,63))
    for addr in reversed(range(64)):
        peer.exchange(2,addr,data[addr])
    out,oe,host = run("microwire",program,peer.pins,HZ,save=True)
    check(records_of(host)==peer.host,"memory host records")
    bus = memory_pins(peer,out,oe)
    memory_decode(bus,peer.commands)
    corrupt = bytearray(bus)
    corrupt[peer.reads[0][0]+peer.half*3] ^= 8
    reject(lambda: memory_decode(corrupt,peer.commands),"93xx decoded command or word")
    extra = MemoryPeer(40)
    extra.exchange(0,48)
    extra.exchange(1,0,65535,count=15)
    extra.exchange(2,0,0,leading=3)
    extra.exchange(2,63,63,count=7)
    extra.exchange(2,63,63)
    out,oe,host = run("microwire",program,extra.pins,HZ)
    check(records_of(host)==extra.host,"partial write leaked or failed recovery")
    memory_pins(extra,out,oe)
    return summary(program,len(peer.commands),["write disabled","damaged read bit","15-bit write",
                   "leading zeros","aborted read"],addresses=64,clock_hz=[750000,600000])
