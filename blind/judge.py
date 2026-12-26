"""Independent wire contracts. No assembler, program text or lane state is used."""
from .rig import check, decode
from v2.usb_eval import host_records


def crc(data):
    # Polynomial long division over the entire message, independently of the lane loop.
    value = (int.from_bytes(data,"big") ^ (255 << (8*(len(data)-1)))) << 8
    while value.bit_length()>8:
        value ^= 0x11d << (value.bit_length()-9)
    return value ^ 255


def changes(bus,bit=0):
    return [i for i in range(1,len(bus)) if (bus[i]^bus[i-1]) & (1<<bit)]


def response(c,out,enable,records):
    if c.name=="am230x":
        start,end = changes(c.inputs)
        check(not any(o & e for o,e in zip(out,enable)), "sensor actively drove high")
        check(not any(enable[:end]) and not any(e & ~1 for e in enable), "sensor contention")
        check(list(host_records(records))==[(2,0,0,(end+7)%65536,(end-start,))], "request record")
        return bytes((level & 1) & ~e for level,e in zip(c.inputs,enable))
    mask = (1<<len(c.pins))-1
    check(enable==bytes([mask])*len(c.inputs), "pin ownership")
    check(not any(records), "unexpected host record")
    return bytes(o&mask for o in out)


def miller(c,bus):
    bits = "0"+"".join(f"{b:08b}"[::-1] for b in c.fields)+"0"
    edges = []
    for n,bit in enumerate(bits):
        if bit=="0" and n and bits[n-1]=="1":
            continue
        start = 64+32*n+16*int(bit)
        edges.extend([start,start+8])
    check(bus[0]==1 and changes(bus)==edges, "Miller pulse position or width")
    return bits


def morse(c,bus):
    edges = []
    time = 200
    for digit in c.fields:
        for symbol in ("-----",".----","..---","...--","....-",".....",
                       "-....","--...","---..","----.")[digit]:
            edges.append(time)
            time += 100 if symbol=="." else 300
            edges.append(time)
            time += 100
        time += 200
    check(bus[0]==0 and changes(bus)==edges and len(bus)-edges[-1]>=700, "Morse keying or gaps")


def st7735(c,bus):
    check(bus[0]==1 and changes(bus)==[37,1508], "display selection")
    times = changes(bus,1)
    check(times==[48+105*b+12*i+d for b in range(14) for i in range(8) for d in (0,5)],
          "display clock pulse or byte gap")
    for t in times[::2]:
        check(not bus[t]&1 and len({x&12 for x in bus[t-2:t+6]})==1,"display setup/hold")
    for bit in (2,3):
        check(all(37<t<1508 and not bus[t]&2 for t in changes(bus,bit)), "display bus glitch")


def qi(c,bus):
    bits = [1]*16
    value, = c.fields
    for x in (1,value,1^value):
        bits += [0]+[(x>>i)&1 for i in range(8)]+[1-bin(x).count("1")%2,1]
    edges = [256+64*i+offset for i,b in enumerate(bits) for offset in ([0,32] if b else [0])]
    edges.append(256+64*len(bits))
    check(bus[0]==0 and changes(bus)==edges,"Qi boundary or half-cell")


def am230x(c,bus):
    start,end = changes(c.inputs)
    edges = [start,end,end+30,end+110,end+190]
    for b in (*c.fields,sum(c.fields)&255):
        for bit in f"{b:08b}":
            edges.extend((edges[-1]+50, edges[-1]+(120 if bit=="1" else 76)))
    edges.append(edges[-1]+50)
    check(changes(bus)==edges and bus[0]==bus[-1]==1, "AM230x timing or release")


def sae_j1850_vpw(c,bus):
    edges = [600,800]
    for x in (*c.fields,crc(c.fields)):
        for i in range(7,-1,-1):
            short = ((x>>i)&1)==(1-i%2)
            edges.append(edges[-1]+(64 if short else 128))
    check(bus[0]==0 and changes(bus)==edges and len(bus)-edges[-1]>=300,"VPW interval or EOF")


TIMING = {f.__name__:f for f in (miller,morse,st7735,qi,am230x,sae_j1850_vpw)}


def observe(c,bus):
    channels = {"qi":0} if c.name=="qi" else {p:i for i,p in enumerate(c.pins)}
    return decode(c.name,bus,c.rate,channels)


def meaning(c,ann):
    def labels(k):
        return [v for key,v in ann if key==k]
    check(not any("err" in k or k=="warn" or "!!" in v or "ERROR" in v or "not OK" in v
                  or "Unknown command" in v for k,v in ann),"decoder warning")
    if c.name=="miller":
        frames = [x.replace(" ","") for x in labels("bitstring")]
        check(len(frames)==1 and len(frames[0])==34 and frames[0][0]==frames[0][-1]=="0",
              "Miller framing")
        data = bytes(int(frames[0][i:i+8][::-1],2) for i in range(1,33,8))
        check(data==c.fields,"Miller payload")
        return data.hex()
    if c.name=="morse":
        check(labels("word")==["".join(map(str,c.fields))], "Morse word")
        return labels("word")[0]
    if c.name=="st7735":
        x,y,h,l = c.fields
        expected = [42,0,x,0,x,43,0,y,0,y,44,h,l,0]
        check([(k,int(v,16)) for k,v in ann if k in ("command","data")]==
              [("command" if i in (0,5,10,13) else "data",b) for i,b in enumerate(expected)],
              "ST7735 address or pixel")
        return f"({x},{y}) RGB565 {h:02x}{l:02x}"
    if c.name=="qi":
        v, = c.fields
        check([int(x,16) for x in labels("byte-data")]==[1,v,1^v] and
              labels("packet-checksum-ok")==["Checksum OK"] and
              labels("packet-data")==[f"Signal Strength: {v}"],"Qi strength or checksum")
        return labels("packet-data")[0]
    if c.name=="am230x":
        humidity = int.from_bytes(c.fields[:2],"big")/10
        value = int.from_bytes(c.fields[2:],"big")
        temp = (value&32767)/10*(-1 if value&32768 else 1)
        check([int(x.split()[-1],16) for x in labels("byte")]==[*c.fields,sum(c.fields)%256]
              and labels("checksum")==["Checksum: OK"] and labels("end")==["End"]
              and labels("humidity")==[f"Humidity: {humidity:.1f} %"]
              and labels("temperature")==[f"Temperature: {temp:.1f} °C"],"sensor readings or checksum")
        return labels("humidity")[0]+", "+labels("temperature")[0]
    if c.name=="sae_j1850_vpw":
        data = bytes(int(x,16) for x in labels("byte"))
        check(labels("sof")==["1x SOF"] and labels("ifs")==["EOF"] and
              data[:-1]==c.fields and len(data)==8,"VPW frame")
        check(data[-1]==crc(data[:-1]),"VPW CRC")
        return data.hex()
    raise ValueError("missing independent decoder judgment")
