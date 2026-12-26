"""Check output timing independently of sigrok's payload annotations."""
from chip import asm
from blind.judge import changes
from .rig import bits,check,decode,image,output_only,reject,run,source,summary,values

HZ = 48_000_000


def tlc5620():
    name = "tlc5620"
    pins = ["clk","data","load","ldac"]
    channels = dict(zip(pins,range(4)))
    def inspect(pads,words):
        ann = decode(name,pads,HZ,channels)
        check(values(ann,"dac-select")==["DAC select: DAC"+"ABCD"[w>>9] for w in words] and
              values(ann,"gain")==[f"Gain: x{1+((w>>8)&1)}" for w in words] and
              values(ann,"value")==[f"DAC value: {w&255}" for w in words],"TLC word")
        events = [k for k,v in ann if k in ("reg-write","voltage-update","voltage-update-all","invalid-cmd")]
        check(events==["reg-write"]*4+["voltage-update-all","voltage-update"],"TLC latch order")
    first = None
    for i in range(64):
        words = [j<<9|((i+j)&1)<<8|((4*i+j)&255) for j in range(4)]
        words.append((i%4)<<9|((i>>1)&1)<<8|(255-i))
        prog = image(name,pins,"1011",words)
        out,oe,host = run(name,prog,bytes(3500),HZ,save=i==0)
        output_only(oe,host,15)
        starts = [85+630*j+(34 if j==4 else 0) for j in range(5)]
        check(changes(out)==[s+24*j for s in starts for j in range(22)],"TLC clock")
        check(changes(out,2)==[s+d for s in starts for d in (549,581)] and
              changes(out,3)==[2591],"TLC load or LDAC")
        for s,word in zip(starts,words):
            for j,b in enumerate(bits(word,11)):
                t = s+j*48
                check(all(x>>1&1==b for x in out[t-8:t+9]),"TLC setup or hold")
        inspect(out,words)
        if i==0:
            first = prog
            reject(lambda: inspect(bytes(x|8 for x in out),words),"TLC latch order")
            bad = bytearray(out)
            bad[starts[0]] ^= 2
            reject(lambda: inspect(bad,words),"TLC word")
    return summary(first,320,["suppressed LDAC","wrong channel"],chip_hz=HZ,clock_hz=1000000,
                   batches=64,staged_per_batch=4,immediate_per_batch=1)


def ir_rc6():
    name = "ir_rc6"
    hz = 1000000
    def inspect(out,toggle,address,command):
        ann = decode(name,out,hz,{"ir":0})
        # Upstream can emit the same header annotation twice, once per edge.
        check(set(values(ann,"field"))=={"Field: 0"} and
              set(values(ann,"togglebit"))=={f"Toggle: {toggle}"} and
              values(ann,"address")==[f"Address: {address:02X}"] and
              values(ann,"command")==[f"Data: {command:02X}"],"RC6 header or payload")
    first = None
    for i in range(256):
        address,command,toggle = i,i^255,(i>>1)&1
        prog = image(name,["ir"],"0",[toggle,address<<8|command])
        out,oe,host = run(name,prog,bytes(30000),hz,save=i==0)
        output_only(oe,host,1)
        levels = [1]*6+[0]*2
        for j,b in enumerate([1,0,0,0,toggle]+bits(address,8)+bits(command,8)):
            width = 2 if j==4 else 1
            levels.extend([b]*width+[1-b]*width)
        expected = bytes(1000)+b"".join(bytes([b])*444 for b in levels)
        check(out==expected.ljust(len(out),b"\0"),"RC6 half-bit or toggle width")
        inspect(out,toggle,address,command)
        if i==0:
            first = prog
            reject(lambda: inspect(out,1,address,command),"RC6 header or payload")
            reject(lambda: inspect(out[:19000],0,address,command),"RC6 header or payload")
    return summary(first,256,["wrong toggle","truncated burst"],chip_hz=hz,half_bit_us=444,mode=0)


def xy_image(x,y):
    def axis(pin,index,words):
        text = source("xy-axis").replace("AXIS",pin).replace("INDEX",str(index)).replace("PAR",str(index+1))
        return text,1,dict(enumerate(words))
    pins = ["clk","sync","x","y"]
    return asm.image(pins,[(source("xy-clock"),2),axis("x",0,x),axis("y",2,y)],
                     dict.fromkeys(pins,"0"))


def xy2_100():
    name = "xy2-100"
    def inspect(pads,pin,words):
        ann = decode(name,pads,HZ,{"clk":0,"sync":1,"data":pin})
        check(not values(ann,"warning") and values(ann,"parity")==["OK"]*4,"XY2 parity or sync")
        check(values(ann,"position")==[str(v if v<32768 else v-65536) for v in words],"XY2 position")
    first = None
    for i in range(64):
        x = [0x8000,0x7fff,0,1] if i==0 else [(i*4099+j*733)&65535 for j in range(4)]
        y = [v^65535 for v in x]
        prog = xy_image(x,y)
        out,oe,host = run(name,prog,bytes(2300),HZ,save=i==0)
        output_only(oe,host,15)
        check(changes(out)==[192+12*k for k in range(161)],"XY2 clock")
        check(changes(out,1)==[192+480*k+d for k in range(4) for d in (0,456)]+[2112],"XY2 sync")
        for pin,words in ((2,x),(3,y)):
            check(all((t-192)%24==0 for t in changes(out,pin)),"XY2 setup or hold")
            for n,v in enumerate(words):
                payload = [0,0,1]+bits(v,16)
                frame = [(out[204+n*480+24*k]>>pin)&1 for k in range(20)]
                check(frame==payload+[sum(payload)%2],"XY2 frame")
            inspect(out,pin,words)
        if i==0:
            first = prog
            bad = bytearray(out)
            bad[204+19*24] ^= 4
            reject(lambda: inspect(bad,2,x),"XY2 parity or sync")
            inspect(bad,3,y)
            bad = bytearray(out)
            bad[204+18*24] &= ~2
            reject(lambda: inspect(bad,2,x),"XY2 parity or sync")
            reject(lambda: inspect(out,2,y),"XY2 position")
    return summary(first,256,["one-axis parity","short sync","swapped axes"],chip_hz=HZ,
                   clock_hz=2000000,axes=2,groups=3,lanes=4,frames_per_burst=4)
