"""Save compact traces and verify claims without a running VM or HDL tools."""
import argparse
from hashlib import sha256
import json
import lzma
import re
from . import bench, coherence
from .build import HERE, WORK, NAMES, digest, sources
from .repair import parse

SAVED = HERE/'evidence'
TIGHT = ('both','fused','mirror')


def sha(data):
    return sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_text())


def compress(filename, data):
    (SAVED/(filename+'.xz')).write_bytes(lzma.compress(data,preset=2))


def unpack(filename):
    return lzma.decompress((SAVED/(filename+'.xz')).read_bytes())


def save():
    SAVED.mkdir(exist_ok=True)
    data = dict(maps={}, repaired=read(WORK/'repairs.json'), tests={}, changes={})
    for n in NAMES:
        path = WORK/n
        data['maps'][n] = read(path/'map.json')
        if digest(path/'mapped.v') != data['maps'][n]['mapped'] or digest(WORK/'fixed'/n/'mapped.v') != data['repaired'][n]['mapped']:
            raise ValueError('wrong mapped hardware')
        tests = {}
        for stage in ('full','smoke','gate','repaired') + (('tight',) if n in TIGHT else ()):
            row = read(path/stage/'result.json')
            raw = (path/stage/'trace.txt').read_bytes()
            if row['trace']!=sha(raw) or row['inputs']!=digest(path/stage/'stim.hex'):
                raise ValueError(f'{n} {stage}: stale trace')
            if stage in ('full','smoke','tight'):
                compress(n+'-'+stage,raw)
            tests[stage] = {k:v for k,v in row.items() if k not in ('rows','boot')}
        data['tests'][n] = tests
    for key in ('snapshot','through'):
        rows = []
        for level in ('rtl','gates'):
            path = WORK/f'{key}-{level}'
            row = read(path/'result.json')
            if digest(path/'trace.txt')!=row['trace'] or digest(path/'stim.hex')!=row['inputs']:
                raise ValueError("inconsistent update trace")
            rows.append(row)
        if rows[0] != dict(rows[1],mapped=None):
            raise ValueError("update traces differ")
        data['changes'][key] = rows[1]
        compress(key,(WORK/f'{key}-gates'/'trace.txt').read_bytes())
    for phase in ('raw','fixed'):
        text = re.sub(r'  /home/\S+/lib/', '  ', (WORK/f'{phase}.log').read_text())
        compress(phase+'.log',text.encode())
    (SAVED/'runs.json').write_text(json.dumps(data,indent=2)+'\n')


def verify_vectors(seq, row, raw):
    if sha(''.join(f'{x:014x}\n' for x in seq).encode())!=row['inputs'] or sha(raw)!=row['trace']:
        raise ValueError("stimulus or response hash differs")


def audit():
    data = read(SAVED/'runs.json')
    reports = {}
    for phase,key in [('raw','maps'),('fixed','repaired')]:
        reports[phase] = parse(unpack(phase+'.log').decode(),data[key])
    summary = {}
    for n in NAMES:
        mapped, fixed = data['maps'][n],data['repaired'][n]
        tests = data['tests'][n]
        if fixed['original']!=mapped['mapped'] or sha(sources(n).encode())!=mapped['rtl']:
            raise ValueError(n+': RTL or repair drift')
        for stage,key in [('gate',mapped),('repaired',fixed)]:
            if tests[stage] != dict(tests['smoke'],gates=True,mapped=key['mapped']):
                raise ValueError(n+': wrong gate replay')
        for stage in ('smoke','full'):
            row = tests[stage]
            seq,frames,boots,total = bench.sample(n,stage)
            raw = unpack(n+'-'+stage)
            verify_vectors(seq,row,raw)
            if (row['clocks']!=len(seq) or row['transactions']!=len(frames) or row['active']!=total
                    or row['rtl']!=mapped['rtl'] or row['design']!=n):
                raise ValueError(n+': incomplete vectors')
            records,starts = bench.check(raw.decode().splitlines(),frames,boots,total)
        rows = bench.summarize(records)
        corners = list(reports['fixed'][n].values())
        if any(x['shorts'] or x['electrical'] or min(x['setup_ns'],x['hold_ns'])<0 for x in corners):
            raise ValueError(n+': unresolved pre-layout constraints')
        result = dict(raw_um2=mapped['area'], repaired_um2=fixed['area'],
                      setup_ns=min(x['setup_ns'] for x in corners),
                      hold_ns=min(x['hold_ns'] for x in corners), arm_cycles=starts,
                      transactions=len(records), smoke_frames=tests['smoke']['transactions'],
                      worst_by_lanes={str(l):{job:rows[f'{job}/{l}']['max'] for job in bench.JOBS}
                                      for l in (1,2,4)}, on_time_4_lanes={})
        for gap in bench.GAPS:
            subset = [r for r in records if r[1]==4 and r[2]==gap and r[0]!='mixed']
            result['on_time_4_lanes'][str(gap)]=[sum(r[4] for r in subset),len(subset)]
        if n in bench.ARMED:
            result['mixed_4_lanes'] = {str(fast):max(r[3] for r in records if r[0]=='mixed'
                                                  and r[1]==4 and r[5]==fast) for fast in (True,False)}
        if n in TIGHT:
            seq,frames,boots,total = bench.sample(n,'tight')
            raw = unpack(n+'-tight')
            row = tests['tight']
            verify_vectors(seq,row,raw)
            if row['rtl']!=mapped['rtl'] or row['transactions']!=len(frames) or row['clocks']!=len(seq):
                raise ValueError('wrong tight sweep')
            tight,_ = bench.check(raw.decode().splitlines(),frames,boots,total)
            result['tight'] = {job:[sum(r[4] for r in tight if r[0]==job),sum(r[0]==job for r in tight)]
                               for job in sorted({r[0] for r in tight})}
        summary[n] = result
    for key, mode in [('snapshot','combo'),('through','mirror')]:
        change = data['changes'][key]
        seq,frames,boots,total,cases,aborts = coherence.vectors(mode=='mirror')
        raw = unpack(key)
        verify_vectors(seq,change,raw)
        records = coherence.check_events(raw.decode().splitlines(),frames,boots,total,aborts)
        if (change['mapped']!=data['repaired'][mode]['mapped'] or change['rtl']!=data['maps'][mode]['rtl']
                or change['frames']!=len(frames) or change['cases']!=[list(c) for c in cases]
                or change['aborts']!=[a[2] for a in aborts] or change['misses']!=0
                or not all(r[4] for r in records) or max(r[3] for r in records)!=change['maximum']):
            raise ValueError('wrong coherence evidence')
    return summary


def restore(phase):
    root = WORK if phase=='raw' else WORK/'fixed'
    log = unpack(phase+'.log').decode()
    parse(log,{n:dict(mapped=digest(root/n/'mapped.v')) for n in NAMES})
    (WORK/(phase+'.log')).write_text(log)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['audit','save','raw','fixed'],nargs='?',default='audit')
    mode = parser.parse_args().mode
    if mode in ('raw','fixed'):
        restore(mode)
    else:
        if mode=='save':
            save()
        summary = audit()
        if mode=='save':
            (SAVED/'comparison.json').write_text(json.dumps(summary,indent=2)+'\n')
        elif summary!=read(SAVED/'comparison.json'):
            raise ValueError("saved comparison differs")
        for name,row in summary.items():
            print(name,row['worst_by_lanes']['4'],row.get('mixed_4_lanes',''))
