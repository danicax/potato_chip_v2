"""Measure external command-to-reply latency on integrated RTL and sampled gates."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from dataclasses import dataclass
import json
from .build import HERE, WORK, TOOLS, MEM, NAMES, call, digest, sources
from .images import memory, preload
from .firmware import NAMES as JOBS

GAPS = (4,6,8,12,16,20,24,32)
ARMED = ('tiny','armed','lean','combo','mirror')


@dataclass
class Frame:
    job: str
    lanes: int
    start: int
    end: int
    last: int
    gap: int
    byte: int
    expected: int
    fast: bool


def oracle(job, x, state):
    if job == 'register':
        if x >= 128:
            return x-128, x-128
        return (state+x) % 256, state
    if job == 'state':
        return (state+x) % 256, (state+x) % 256
    if job == 'lookup' or job == 'mixed' and x >= 128:
        return ((x%16)*73+41)%256, state
    return x if job == 'echo' else x ^ 165, state


def sample(mode, scale):
    stream, frames, boots = [], [], []
    clock = 0
    for job in JOBS + (('mixed',) if mode in ARMED else ()):
        for lanes in ((4,) if scale=='tight' else (1,2,4)):
            # Image loads while stopped. Prime the synchronous SRAM before starting.
            turns = (lanes-1)<<9
            for a, value in enumerate(memory(mode, job)):
                stream.append((1<<51) | a<<43 | value<<11 | turns | 4)
            stream.extend([turns|4]*3)
            pre = bool(preload(mode, job))
            boot = (112 if pre and job == 'lookup' else 20)*lanes + 12
            boots.append((job, lanes, clock, clock+boot, pre))
            base = (1<<52) | turns
            stream.extend([base|4]*boot)
            epoch = clock
            clock += boot
            state = 0
            requests = []
            # Vary the command byte, direction, scheduler phase and peer deadline.
            if scale == 'tight':
                # The complete byte space in every lane phase at the earliest
                # peer deadline. Permute it to expose state and update ordering.
                requests.extend((4,phase,(149*i+53+phase*41)%256)
                                for phase in range(4) for i in range(256))
            for gap in (GAPS if scale == 'full' else () if scale=='tight' else (4,32)):
                for phase in range(lanes):
                    for x in (0xd3,0x2a):
                        requests.append((gap, phase, x))
            if scale == 'full' and lanes == 4:
                requests.extend((32, (i//4)%4, (149*i+53)%256) for i in range(256))
            for gap, phase, x in requests:
                start = clock
                vals = []
                # External input bits are stable before each rising sample edge.
                # Align the last command bit with a specified lane phase.
                pad = (phase-(clock-epoch+60)) % lanes
                vals.extend([4]*pad)
                for k in range(7,-1,-1):
                    b = (x>>k)&1
                    vals.extend([b]*4)
                    if k:
                        vals.extend([2|b]*4)
                last = clock+len(vals)
                high = min(gap//2,4)
                vals.extend([2|b]*high + [b]*(gap-high))
                for _ in range(8):
                    vals.extend([2]*4+[0]*4)
                vals.extend([4]*9)
                stream.extend([base | ((gap-4)<<3) | v for v in vals])
                clock += len(vals)
                want, state = oracle(job,x,state)
                frames.append(Frame(job, lanes, start, clock, last, gap, x, want,
                                    pre and (job != 'mixed' or x < 128)))
    return stream, frames, boots, clock


def check(trace, frames, boots, total):
    if len(trace) != total:
        raise ValueError(f'trace length {len(trace)} != {total}')
    # Bits are error, missed, enabled, background, hit, emit, take, rx, oe, miso.
    if any(len(s)!=13 or set(s[:10])-set('01') or s[0]!='0' for s in trace):
        raise ValueError('fault or unknown '+str(next((i,s) for i,s in enumerate(trace)
                         if len(s)!=13 or set(s[:10])-set('01') or s[0]!='0')))
    bits = [int(s[:10],2) for s in trace]
    starts = {}
    for job, k, lo, hi, pre in boots:
        if any(v & 0x13e for v in bits[lo:hi]):
            raise ValueError("unsolicited boot activity")
        enabled = [i-lo for i in range(lo,hi) if bits[i]&128]
        if bool(enabled)!=pre:
            raise ValueError(f'arm failed {job} {k}')
        if enabled:
            starts[f'{job}/{k}'] = enabled[0]
    records = []
    for f in frames:
        def where(bit):
            return [i for i in range(f.start,f.end) if bits[i] & (1<<bit)]
        emit = where(4)
        takes = where(3)
        if (where(2)!=[f.last+2] or where(5)!=([f.last+2] if f.fast else [])
                or len(emit)!=1 or len(takes)!=int(not f.fast) or (f.lanes>1 and not where(6))):
            raise ValueError(f'bad handoff {f} emit={emit} takes={takes} rx={where(2)} hit={where(5)}')
        if int(trace[emit[0]][11:],16) != f.expected:
            raise ValueError(f'wrong computation {f}: {trace[emit[0]]}')
        visible = emit[0]+1
        delay = visible-f.last
        ready = f.last+f.gap
        ontime = visible < ready
        if delay < 3 or len(where(8)) != int(not ontime):
            raise ValueError(f'bad deadline flag {f}, latency {delay}, miss {where(8)}')
        # Check every output-enable cycle, plus both setup and sample for each bit.
        # The synchronized final falling edge releases the response 3 cycles later.
        if where(1) != (list(range(visible,ready+63)) if ontime else []):
            raise ValueError(f'bad drive interval {f}, first {visible}, got {where(1)[:4]}..{where(1)[-3:]}')
        if ontime:
            for j in range(8):
                lo = visible if j == 0 else ready+8*j-1
                hi = ready+8*j+7
                if any((bits[i]&1) != ((f.expected>>(7-j))&1) for i in range(lo,hi)):
                    raise ValueError(f'bad response bit {j} on {f}')
        records.append((f.job,f.lanes,f.gap,delay,ontime,f.fast))
    return records, starts


def summarize(records):
    rows = {}
    for job,k in sorted({(r[0],r[1]) for r in records}):
        part = [r for r in records if r[:2]==(job,k)]
        delays = [r[3] for r in part]
        rows[f'{job}/{k}'] = dict(min=min(delays), max=max(delays), count=len(part),
            accelerated=sum(r[5] for r in part),
            histogram=dict(sorted(Counter(delays).items())),
            deadlines={str(gap):[sum(r[4] for r in part if r[2]==gap),sum(r[2]==gap for r in part)]
                       for gap in sorted({r[2] for r in part})})
    return rows


def simulate(mode, scale, gate=False, fixed=False):
    path = WORK/mode
    path.mkdir(exist_ok=True, parents=True)
    folder = path/('repaired' if fixed else 'gate' if gate else scale)
    folder.mkdir(exist_ok=True)
    stream, frames, boots, total = sample(mode,scale)
    (folder/'stim.hex').write_text(''.join(f'{v:014x}\n' for v in stream))
    src = sources(mode)
    (folder/'design.sv').write_text(src)
    if gate:
        row = json.loads((path/'map.json').read_text())
        if row['rtl'] != digest(folder/'design.sv') or row['mapped'] != digest(path/'mapped.v'):
            raise ValueError("stale map")
        net = path/'mapped.v'
        if fixed:
            repair = json.loads((WORK/'repairs.json').read_text())[mode]
            net = WORK/'fixed'/mode/'mapped.v'
            if repair['original'] != row['mapped'] or digest(net)!=repair['mapped']:
                raise ValueError("stale repair")
        files = [TOOLS/'sg13cmos5l_udp.v', TOOLS/'sg13cmos5l_stdcell.v',net]
    else:
        files = ['design.sv']
    call(folder,'compile.log','iverilog','-g2012','-s','bench','-o','bench.vvp',HERE/'pins.sv',MEM,*files)
    call(folder,'run.log','vvp','-n','bench.vvp',f'+n={len(stream)}')
    trace = (folder/'trace.txt').read_text().splitlines()
    records, starts = check(trace, frames, boots, total)
    if gate and digest(folder/'trace.txt') != digest(path/'smoke'/'trace.txt'):
        raise ValueError("gate/RTL discrepancy")
    result = dict(design=mode, scale=scale, gates=gate, clocks=len(stream), transactions=len(frames),
                  active=total, boot=starts, rows=summarize(records), inputs=digest(folder/'stim.hex'),
                  rtl=digest(folder/'design.sv'), trace=digest(folder/'trace.txt'))
    if gate:
        result['mapped'] = digest(net)
    (folder/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(mode,scale,gate,len(frames),[(k,v['max']) for k,v in result['rows'].items() if k.endswith('/4')],flush=True)
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('names',nargs='*')
    ap.add_argument('--scale',choices=['full','smoke','gate','repaired','tight'],default='full')
    args = ap.parse_args()
    names = args.names or NAMES
    with ThreadPoolExecutor(3) as pool:
        results = dict(zip(names, pool.map(lambda n: simulate(n,'smoke' if args.scale in ('gate','repaired') else args.scale,
                                                        gate=args.scale in ('gate','repaired'), fixed=args.scale=='repaired'), names)))
    if set(names)==set(NAMES):
        (WORK/f'{args.scale}.json').write_text(json.dumps(results,indent=2)+'\n')


if __name__ == '__main__':
    main()
