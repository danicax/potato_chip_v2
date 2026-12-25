"""Assemble an experimental lane group and map it without changing S13."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from hashlib import sha256
import json
import subprocess
import sys
from . import fused, mirror

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT/'build/latency'
RTL = ROOT/'chip/rtl'
TOOLS = ROOT/'.tools'
LIB = TOOLS/'sg13cmos5l_typ.lib'
MEM = ROOT/'pulse/rtl/sram_256x32_sim.v'
NAMES = ('queued','rx','tx','both','fused','tiny','armed','lean','combo','mirror')
MACRO = 'RM_IHPSG13_1P_256x32_c2_bm_bist'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def call(path, log, *cmd):
    with (path / log).open('w') as out:
        run = subprocess.run(cmd, cwd=path, stdout=out, stderr=subprocess.STDOUT, timeout=360)
    if run.returncode:
        raise ValueError(f"{path}/{log}\n" + (path/log).read_text()[-1400:])


def sources(name):
    if name not in NAMES:
        raise ValueError(name)
    lane = fused.source() if name in ('fused','lean','combo','mirror') else (RTL/'lane_group.sv').read_text()
    memory = (RTL/'tt_lanes.sv').read_text().split('module lane_memory (')[1]
    bridge = name if name in NAMES[:4] else 'both'
    top = (HERE/'hybrid.sv').read_text()
    arm = {'armed':2, 'tiny':1, 'lean':1, 'combo':2, 'mirror':2}.get(name, 0)
    text = '\n'.join([lane, 'module lane_memory ('+memory, (HERE/'bridges'/f'{bridge}.sv').read_text(),
                      (HERE/'armed.sv').read_text(), top.replace('integer ARM = 0', f'integer ARM = {arm}')])
    return mirror.source(text) if name == 'mirror' else text


def map_design(name):
    path = WORK / name
    path.mkdir(exist_ok=True, parents=True)
    (path/'design.sv').write_text(sources(name))
    script = (f"read_verilog -sv {RTL/'macro.sv'} design.sv; synth -top hybrid -flatten -noabc; "
              f"check -assert; dfflibmap -liberty {LIB}; abc -liberty {LIB}; clean; delete t:$scopeinfo; "
              f"tee -q -o stats.json stat -liberty {LIB} -json; write_verilog -noattr -noexpr mapped.v")
    call(path, 'map.log', 'yosys', '-p', script)
    stats = json.loads((path/'stats.json').read_text())['design']
    cells = stats['num_cells_by_type']
    if cells.get(MACRO) != 1 or any(k != MACRO and (not k.startswith('sg13cmos5l_') or 'latch' in k) for k in cells):
        raise ValueError(cells)
    row = dict(area=stats['area'], flops=sum(v for k,v in cells.items() if k.startswith('sg13cmos5l_df')),
               cells=sum(cells.values())-1, sram=cells[MACRO], rtl=digest(path/'design.sv'),
               mapped=digest(path/'mapped.v'), liberty=digest(LIB))
    (path/'map.json').write_text(json.dumps(row, indent=2)+'\n')
    print(name,row['area'],row['cells'],flush=True)
    return row


if __name__ == '__main__':
    names = sys.argv[1:] or NAMES
    with ThreadPoolExecutor(3) as pool:
        outputs = dict(zip(names, pool.map(map_design, names)))
    if set(names) == set(NAMES):
        (WORK/'area.json').write_text(json.dumps(outputs, indent=2)+'\n')
