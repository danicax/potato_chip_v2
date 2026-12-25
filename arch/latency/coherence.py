"""Independent four-lane stress around data writes, table refresh, and frame abort."""
import json
from chip import asm
from . import fused, firmware
from .images import preload, memory
from .build import WORK, HERE, MEM, TOOLS, sources, call, digest
from .bench import Frame, check

OLD = (73*5+41)%256
NEW = 218


def update_image(mirror):
    # Lane 1 writes SRAM[5] on clock 404. It explicitly refreshes the local
    # byte on clock 513. Other lanes run their usual background loop.
    words = fused.words('lookup')
    loader = preload('combo','lookup').replace('set A 0\nput A 0','set A 32768\nput A 0')
    startup = """if B == 1 writer
                 if B != 0 bg
    """ + loader + """
                 goto serve
         writer: set A 218
                 set B 400
                 until B
                 st A 0 5
                 set A 1498
                 set B 512
                 until B
                 put A 4
             bg: put B 6
                 goto bg
          serve: goto serve"""
    if mirror:
        # No explicit write to the local table after initialization.
        startup = startup.replace('                 put A 4\n             bg:', '                 put A 6\n             bg:')
    # Relocate labels to the appended part of the instruction image.
    prefix = asm.Lanes([], most=4).assemble(startup)
    start = len(words)
    words[0] = asm.encode('goto',(start,),1)
    for op,args,clocks in prefix:
        a = list(args)
        if op == 'goto' or op == 'if':
            a[-1] = 1 if a[-1] == len(prefix)-1 else a[-1]+start
        words.append(asm.encode(op,a,clocks))
    assert len(words) < 128
    result = words+[0]*(256-len(words))
    for n, val in firmware.data('lookup').items():
        result[255-n//2] |= val << ((n%2)*16)
    return result


def sweep_image():
    # After boot, overwrite every mirrored byte via real ST instructions.
    # An unrelated write outside the mirrored window must not alias entry 0.
    values = [(i*37+7) % 256 for i in range(16)]
    writes = ''.join(f'set A {0x5a00+v}\nst A 0 {i}\n' for i,v in enumerate(values+[248]))
    code = asm.Lanes([], most=4).assemble('if B != 0 bg\n' + preload('mirror','lookup') +
                writes + 'done: goto done\nbg: put B 6\ngoto bg')
    asm.fits(code,firmware.data('lookup'))
    result = memory('mirror','lookup')
    result[:len(code)] = [asm.encode(*ins) for ins in code]
    return result,values


def vectors(mirror):
    stim, frames, boots, cases = [], [], [], []
    base = (1<<52) | (3<<9)
    total = 0

    def boot(image, warm):
        nonlocal total
        stim.extend((1<<51) | i<<43 | w<<11 | 3<<9 | 4 for i,w in enumerate(image))
        stim.extend([3<<9 | 4]*3 + [base | 4]*warm)
        boots.append(('stress',4,total,total+warm,True))
        total += warm

    def bits(x):
        return [((x>>k)&1) | (2 if j>=4 else 0) for k in reversed(range(8)) for j in range(8)]

    def frame(x, want, fast, gap):
        nonlocal total
        start = total
        pins = bits(x)[:60] + [2]*(gap//2) + [0]*(gap-gap//2)
        pins[60:60+gap] = [v | (x&1) for v in pins[60:60+gap]]
        pins.extend(([2]*4+[0]*4)*8 + [4])
        stim.extend(base | (gap-4)<<3 | p for p in pins)
        total += len(pins)
        frames.append(Frame('stress',4,start,total,start+60,gap,x,want,fast))

    img = update_image(mirror)
    for kind, center in [('sram',404), ('snapshot',404 if mirror else 513), ('between',448)]:
        for offset in range(-8,9):
            last = center-2+offset
            boot(img,last-60)
            if kind == 'sram':
                accept = ((last+2+3)//4)*4
                value = NEW if accept+3 > 404 else OLD
                frame(0x85,value,False,12)
            else:
                value = NEW if last+2 > (404 if mirror else 513) else OLD
                frame(0x05,value,True,4)
            cases.append((kind,offset,value))
            # One inactive CS sample, then alternate a live read and the snapshot.
            frame(0x85,NEW,False,12)
            frame(0x05,NEW,True,4)
    if mirror:
        image, values = sweep_image()
        boot(image,600)
        for i,value in enumerate(values):
            frame(i,value,True,4)
    # Cancel before each of the eight sample edges. No state update or response.
    # Interrupt after acceptance as well. A counted command commits exactly once
    # even when its reply is abandoned. Test a high CS pulse of one sample.
    aborts = []
    img = memory('combo','state')
    for cut in list(range(4,61,8)) + [61,62,63,64]:
        boot(img,80)
        lo = total
        partial = bits(173)[:cut] + [4]
        stim.extend(base|v for v in partial)
        total += len(partial)
        aborts.append((lo,total,cut))
        frame(0,173 if cut>60 else 0,True,4)
    return stim,frames,boots,total,cases,aborts


def check_events(trace,frames,boots,total,aborts):
    # The last two synchronization clocks of an aborted command may be in
    # the following frame's first low clock phase. Account separately.
    # Validate the entire overlap here, then start normal checking three
    # cycles into the next command's first four-cycle low phase.
    for lo,hi,cut in aborts:
        part = trace[lo:hi+3]
        fired = [(i,t[11:]) for i,t in enumerate(part) if t[5]=='1']
        if fired != ([(62,'ad')] if cut>60 else []):
            raise ValueError((cut,fired))
        active = [i for i,t in enumerate(part) if t[8]=='1']
        if active != (list(range(63,cut+3)) if cut>60 else []):
            raise ValueError(('incorrect abort output',cut,active))
        for i,line in enumerate(part):
            want = '1101' if cut>60 and i==62 else '0000'
            if line[4:8]!=want or line[1]!='0':
                raise ValueError(('abort event',cut,i,line))
        next(f for f in frames if f.start==hi).start += 3
    rows, _ = check(trace,frames,boots,total)
    return rows


def run(gates=False, mode='combo'):
    prefix = 'through-' if mode == 'mirror' else 'snapshot-'
    path = WORK/(prefix+('gates' if gates else 'rtl'))
    path.mkdir(exist_ok=True,parents=True)
    seq,frames,boots,total,cases,aborts = vectors(mode=='mirror')
    (path/'stim.hex').write_text(''.join(f'{v:014x}\n' for v in seq))
    (path/'design.sv').write_text(sources(mode))
    net = WORK/'fixed'/mode/'mapped.v'
    files = [TOOLS/'sg13cmos5l_udp.v',TOOLS/'sg13cmos5l_stdcell.v',net] if gates else ['design.sv']
    call(path,'compile.log','iverilog','-g2012','-s','bench','-o','bench.vvp',HERE/'pins.sv',MEM,*files)
    call(path,'run.log','vvp','-n','bench.vvp',f'+n={len(seq)}')
    trace = (path/'trace.txt').read_text().splitlines()
    rows = check_events(trace,frames,boots,total,aborts)
    digest_out = digest(path/'trace.txt')
    if gates and digest_out != digest(WORK/(prefix+'rtl')/'trace.txt'):
        raise ValueError("repaired gate replay disagrees")
    result = dict(frames=len(frames), cases=cases, aborts=[cut for _,_,cut in aborts],
                  rtl=digest(path/'design.sv'), mapped=digest(net) if gates else None,
                  inputs=digest(path/'stim.hex'), trace=digest_out,
                  maximum=max(r[3] for r in rows), misses=sum(not r[4] for r in rows))
    (path/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print('gates',gates,len(frames),'complete frames,',len(aborts),'aborts',result['misses'],'misses',flush=True)
    return result


if __name__ == '__main__':
    import sys
    for name in sys.argv[1:] or ('combo','mirror'):
        run(False, name)
        run(True, name)
