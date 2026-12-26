"""Map every byte in the draw to a concrete field. The executable is fixed per role."""
from dataclasses import dataclass
from typing import Tuple
from chip import asm
from .rig import HERE


@dataclass(frozen=True)
class Case:
    name: str
    rate: int
    inputs: bytes
    payload: bytes
    fields: bytes
    data: Tuple[int,...]
    pins: tuple = ("data",)
    idle: str = "0"

    def image(self):
        source = (HERE/"firmware"/(self.name+".asm")).read_text()
        return asm.image(self.pins,[(source,1,dict(enumerate(self.data)))],dict(zip(self.pins,self.idle)))


def cases(task):
    name = task["decoder"]
    payload = bytes.fromhex(task["payload"])
    width = {"qi":1,"sae_j1850_vpw":2}.get(name,4)
    for i in range(0,len(payload),width):
        p = payload[i:i+width]
        if name=="miller":
            yield Case(name,3_392_000,bytes(1400),p,p,(2,*(256+x for x in p),2),idle="1")
        elif name=="morse":
            digits = bytes(x%10 for x in p)
            # Each digit has five elements. Low bits are sent first, 1 for a dash.
            table = (63,62,60,56,48,32,33,35,39,47)
            yield Case(name,1000,bytes(10000),p,digits,(*digits,*table))
        elif name=="st7735":
            x,y = p[0]%128,p[1]%160
            stream = (42,256,256+x,256,256+x,43,256,256+y,256,256+y,44,256+p[2],256+p[3],0)
            yield Case(name,48_000_000,bytes(1800),p,bytes((x,y,*p[2:])),stream,
                       ("cs","clk","mosi","dc"),"1000")
        elif name=="qi":
            yield Case(name,128_000,bytes(3800),p,p,(0,0,0,p[0]))
        elif name=="am230x":
            humidity = int.from_bytes(p[:2],"big")%1001
            temperature = int.from_bytes(p[2:],"big")%400 | ((p[2]&128)<<8)
            values = humidity.to_bytes(2,"big")+temperature.to_bytes(2,"big")
            request = bytes([1])*(100+i)+bytes(1000+100*i)+bytes([1])*5600
            yield Case(name,1_000_000,request,p,values,tuple(values),("sda",),"Z")
        elif name=="sae_j1850_vpw":
            frame = bytes.fromhex("486b10410c")+p
            yield Case(name,1_000_000,bytes(10000),p,frame,tuple(frame))
        else:
            raise ValueError("unattempted task "+name)
