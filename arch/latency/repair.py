"""Apply the same conservative pre-layout timing repairs to each mapped hybrid."""
from collections import Counter
import json
import re
from .build import WORK, HERE, LIB, NAMES, MACRO, digest

CORNERS = ('slow_1p08V_125C','typ_1p20V_25C','fast_1p32V_m40C')
DELAY = 'sg13cmos5l_dlygate4sd1_1'
BUFFER = 'sg13cmos5l_buf_8'


def parse(log, maps):
    result = {n:{} for n in NAMES}
    for section in re.split(r'^@@ ', log, flags=re.M)[1:]:
        label, file, cell, sram, script = section.splitlines()[:5]
        n, c = label.split()
        if (c not in CORNERS or c in result[n] or file.split()[0] != maps[n]['mapped']
                or script.split()[0] != digest(HERE/'timing.tcl')
                or not cell.endswith(f'sg13cmos5l_stdcell_{c}.lib')
                or not sram.endswith(MACRO+'_'+c.replace('m40C','m55C')+'.lib')
                or re.search(r'^(Error|Warning)', section, re.M)):
            raise ValueError("wrong timing report "+label)
        header, rest = section.split('@@short')
        shorts = rest.split('@@setup')[0]
        pins = re.findall(r'^(\S+) .*\(VIOLATED\)$', shorts, re.M)
        electrical = re.findall(r'^(\S+) .*\(VIOLATED\)$', header, re.M)
        setup, hold = [float(re.search(r'^worst slack '+key+r' ([-.\d]+)$',header,re.M)[1])
                       for key in ('max','min')]
        if len(pins)!=shorts.count('(VIOLATED)') or bool(pins)!=(hold<0) or len(electrical)!=header.count('(VIOLATED)'):
            raise ValueError('incomplete timing report')
        result[n][c] = dict(setup_ns=setup, hold_ns=hold, shorts=pins, electrical=electrical,
                            cell=cell.split()[0], sram=sram.split()[0])
    if any(set(v)!=set(CORNERS) for v in result.values()):
        raise ValueError("missing corner")
    return result


def fix(name, raw, timing):
    text = (WORK/name/'mapped.v').read_text()
    if digest(WORK/name/'mapped.v') != raw['mapped']:
        raise ValueError('map changed')
    cells, extra = Counter(), []
    def path(src, stages, dest=None):
        for i, cell in enumerate(stages):
            net = f'patch_{len(extra)}'
            if dest and i == len(stages)-1:
                net = dest
            else:
                extra.append(f'  wire {net};')
            extra.append(f'  {cell} fix_{len(extra)} (.A({src}), .X({net}));')
            cells[cell] += 1
            src = net
        return src

    # A first pass limited to negative slack left just 0.04 ps on a
    # neighboring endpoint. Apply the same two delays to all register
    # inputs here. This is deliberately conservative before placement.
    endpoints = set(re.findall(r'  sg13cmos5l_dfrbpq_1 (_\d+_) ',text))
    if len(endpoints) != raw['flops']:
        raise ValueError("unexpected register type")
    def ff(m):
        if m[2] not in endpoints:
            return m[0]
        endpoints.remove(m[2])
        return m[1]+path(m[3],[DELAY]*2)+')'
    text = re.sub(r'(  sg13cmos5l_dfrbpq_1 (_\d+_) \(\n    \.CLK\(clk\),\n    \.D\()([^)]+)\)', ff, text)
    if endpoints:
        raise ValueError('unknown endpoints')
    # Split the fanout of the serial input and identified electrical offenders.
    def buffer(m):
        net = f'origin_{len(extra)}'
        extra.append(f'  wire {net};')
        path(net,[BUFFER],m[2])
        return m[1]+net+')'
    for driver in sorted({pin.split('/')[0] for t in timing.values() for pin in t['electrical']
                          if re.fullmatch(r'_\d+_/[QXY]',pin)}):
        text,count = re.subn(r'(  sg13cmos5l_\w+ '+driver+r' \(\n[^;]*?\.[QXY]\()([^)]+)\)',buffer,text)
        if count!=1:
            raise ValueError('driver mismatch')
    # Charge every SRAM address, data, mask and enable bit. Each data-mask
    # half is identical, so share the delay chain, then drive its 16 loads.
    spec = dict(A_ADDR=8,A_DIN=32,A_BM=32,A_WEN=1,A_REN=1,A_DOUT=32)
    for port,width in spec.items():
        m = re.search(r'    \.'+port+r'\(([^)]+)\)',text)
        if not m:
            raise ValueError(port)
        net = 'ram_'+port
        extra.append(f'  wire [{width-1}:0] {net};')
        if port == 'A_BM':
            source = [w.strip().split()[0]+' '+w.strip().split()[1] for w in m[1].strip('{} ').split(',')][::-1]
            if source != [source[0]]*16+[source[16]]*16:
                raise ValueError("different mask shape")
            for k in (0,16):
                wire = path(source[k],[DELAY]*8 + [BUFFER])
                extra.extend(f'  assign {net}[{j}] = {wire};' for j in range(k,k+16))
        else:
            for i in range(width):
                pin = f'{net}[{i}]'
                orig = m[1]+(f'[{i}]' if width>1 else '')
                if port == 'A_DOUT':
                    path(pin,[BUFFER],orig)
                else:
                    path(orig,[DELAY]*8,pin)
        text = text[:m.start(1)]+net+text[m.end(1):]
    pos = text.index('  sg13cmos5l_')
    text = text[:pos]+'\n'.join(extra)+'\n'+text[pos:]
    dest = WORK/'fixed'/name
    dest.mkdir(parents=True,exist_ok=True)
    (dest/'mapped.v').write_text(text)
    liberty = LIB.read_text()
    area = raw['area']
    for cell, count in cells.items():
        block = liberty.split(f'cell ({cell}) {{',1)[1]
        area += count*float(re.search(r'area\s*:\s*([0-9.]+);',block)[1])
    return dict(area=round(area,4), cells=cells, mapped=digest(dest/'mapped.v'), original=raw['mapped'])


def main():
    maps = {n:json.loads((WORK/n/'map.json').read_text()) for n in NAMES}
    reports = parse((WORK/'raw.log').read_text(),maps)
    results = {n:fix(n,maps[n],reports[n]) for n in NAMES}
    for n, row in results.items():
        print(n,row['area'],row['cells'])
    (WORK/'repairs.json').write_text(json.dumps(results, indent=2)+'\n')


if __name__ == '__main__':
    main()
