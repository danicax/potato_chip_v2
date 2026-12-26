"""Input-only applications. Check both the reference decoder and the chip's host stream."""
from .rig import bits,check,decode,image,quiet,records_of,reject,run,summary,values


def receive(name,program,inputs,hz,expected,save=True):
    out,oe,host = run(name,program,inputs,hz,save)
    quiet(oe)
    records = records_of(host)
    check(records==expected,f"{name} host mismatch: {records[:5]} vs {expected[:5]}")
    return host


def timestamps(pads,records,width,delays,skip=0):
    # Counters are 16 bits. Each record carries its issue time, independent
    # of when the host drained it. Repeated frames span counter wrap.
    rises = [i for i in range(1,len(pads)) if pads[i]&1 and not pads[i-1]&1]
    expected = [(t+delay)%65536 for i,t in enumerate(rises[skip+width-1::width]) for delay in delays(i)]
    check([r[3] for r in records]==expected,"host timestamps")


def caliper():
    name = "caliper"
    program = image(name,["clk","data"],"ZZ")
    hz = 250000
    frames = [(n,flags) for flags in (0,16,128,144) for n in (0,1,99,100,2000,32768,65535)]
    def encode(x,flags,h):
        return b"".join(bytes([v<<1])*h+bytes([1|v<<1])*h
                        for v in bits(flags<<16|x,24)[::-1])+bytes(40)
    pads = bytes(64)+b"".join(encode(x,f,10+i%5) for i,(x,f) in enumerate(frames))
    host = receive(name,program,pads,hz,[(1,x,f) for x,f in frames])
    timestamps(pads,host,24,lambda i:[9+(frames[i][1]>>7)])
    ann = decode(name,pads,hz,{"clk":0,"data":1})
    def readings(items):
        result = []
        for _,_,_,_,(n,flags) in items:
            scale,unit = (2000,"in") if flags&128 else (100,"mm")
            result.append(f"{(-n if flags&16 else n)/scale}{unit}")
        check(ann==[("measurement",v) for v in result],"caliper sign or units")
    readings(host)
    damaged = list(host)
    damaged[1] = (*host[1][:4],(1,16))
    reject(lambda: readings(damaged),"caliper sign or units")
    truncated = bytes(64)+encode(0xaff0,0,12)[:23*24]+bytes(2700)+encode(25,128,12)
    receive(name,program,truncated,hz,[(4,1),(1,25,128)],False)
    check(len(values(decode(name,truncated,hz,{"clk":0,"data":1}),"warning"))==1,
          "missing caliper timeout annotation")
    return summary(program,len(frames),["flipped sign","missing final clock then recovery"],
                   chip_hz=hz,half_period_ticks=[10,11,12,13,14],timeout_ms=10)


def sdq():
    name = "sdq"
    program = image(name,["sdq"],"Z")
    hz = 10_000_000
    def pulse(width):
        return bytes(width)+bytes([1])*(100-width if width<100 else 50)
    def byte(x):
        return b"".join(pulse(25 if bit else 75) for bit in bits(x,8)[::-1])
    def read(pads,expected,save=False):
        host = receive(name,program,pads,hz,expected,save)
        if save:
            timestamps(pads,host[1:],8,lambda i:[11+2*(i>>7)],skip=1)
        ann = decode(name,pads,hz,{"sdq":0},{"bitrate":100000})
        check([(k,v) for k,v in ann if k in ("break","byte")]==
              [("break","Break") if kind==2 else ("byte",f"Byte: 0x{v:02x}") for kind,v in records_of(host)],
              "SDQ packet disagreement")
    idle = bytes([1])*100
    stream = idle+pulse(160)+b"".join(byte(x) for x in range(256))
    expected = [(2,0)]+[(1,x) for x in range(256)]
    read(stream,expected,True)
    read(idle+byte(255)[:500]+pulse(121)+byte(128),[(2,0),(1,128)])
    read(idle+byte(1)+bytes(1000),[(1,1)])
    read(idle+b"".join(pulse(w) for w in [49,50,51,75,119,120,25,75]),[(1,67)])
    reject(lambda: read(idle+byte(1),[(1,128)]))
    return summary(program,256,["break mid-byte","stuck low","50/51 and 120/121 boundaries",
                                "reversed bit order"],chip_hz=hz,bitrate=100000)


def tdm_audio():
    name = "tdm_audio"
    hz = 48_000_000
    program = image(name,["clock","frame","data"],"ZZZ")
    groups = [[0x8001,0x7ffe,0xa55a,1],[0,65535,0x8000,0x7fff]]
    groups.extend([[(i*3911+j*1753)&65535 for j in range(4)] for i in range(62)])
    def frame(words):
        cells = [2]+[v<<2 for x in words for v in bits(x,16)]
        return b"".join(bytes([c])*8+bytes([c|1])*8 for c in cells)+bytes(64)
    pads = bytes(64)+b"".join(frame(words) for words in groups)
    expected = [(1,i,x) for words in groups for i,x in enumerate(words)]
    host = receive(name,program,pads,hz,expected)
    timestamps(pads,host,65,lambda i:[22,29,36,43])
    ann = decode(name,pads,hz,{"clock":0,"frame":1,"data":2},{"channels":4,"bps":16})
    def order(items):
        check(ann==[(f"ch{i+1}",f"Channel {i+1}: {v:04x}") for _,i,v in items],"TDM slot or value")
    order(records_of(host))
    reject(lambda: order([expected[1],expected[0],*expected[2:]]),"TDM slot or value")
    prefix = bytes(64)+frame(groups[1])[:42*16]
    receive(name,program,prefix+frame(groups[0]),hz,expected[:4],False)
    receive(name,program,prefix+bytes(512),hz,[],False)
    return summary(program,len(groups),["swapped slots","early sync then recovery","clock stopped mid-slot"],
                   chip_hz=hz,bclk_hz=3000000,slots=4,slot_bits=16)
