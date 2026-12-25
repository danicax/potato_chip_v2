"""Program all datapaths through the lane's 32-bit instruction memory."""
from chip import asm
from . import firmware, fused


def preload(mode, job):
    # R0 routes a matching command to the local action; R1 selects its branch.
    # R2/R3 are {mask,xor}, R4 writes {index,value}; R5 commits mode and enable.
    # Each mode selects add-accumulator, update-accumulator and table lookup.
    # The combined example passes high-half commands to a real lane program.
    mode = {'lean':'tiny', 'combo':'armed', 'mirror':'armed'}.get(mode,mode)
    if mode not in ('tiny','armed') or mode == 'tiny' and job == 'lookup':
        return ''
    route = 0x8000 if job == 'mixed' else 0
    predicate = 0x8080
    transform = 0xff00
    low = high = transform
    op0 = op1 = 0
    if job in ('xor','mixed'):
        low = high = transform | 0xa5
    elif job == 'state':
        op0 = op1 = 3
    elif job == 'register':
        high = 0x7f00
        op0, op1 = 1, 2
    elif job == 'lookup':
        op0 = op1 = 4
    lines = []
    for i,v in enumerate([route, predicate, low, high]):
        lines.extend([f'set A {v}', f'put A {i}'])
    if job == 'lookup':
        # Populate the local memory from the actual SRAM. No constants in the RTL.
        for i in range(16):
            lines.extend([f'ld A 0 {i}', f'or A {i<<8}', 'put A 4'])
    lines.extend([f'set A {0x8000 | (op1<<3) | op0}', 'put A 5'])
    return '\n'.join(lines)+'\n'


def memory(mode, job):
    actual = 'lookup' if job == 'mixed' else job
    if mode in ('fused','lean','combo','mirror'):
        words = fused.words(actual)
        setup = preload(mode, job)
        if setup:
            # Trampoline leaves absolute addresses inside the handler intact.
            loader = [asm.encode(*ins) for ins in asm.Lanes([], most=4).assemble(setup)]
            words[0], first = asm.encode('goto',(len(words),),1), words[0]
            words.extend([first, *loader, asm.encode('goto',(1,),1)])
    else:
        src = firmware.program(actual)
        src = src.replace('receive: take A', preload(mode, job)+'receive: take A')
        code = asm.Lanes([], most=4).assemble(src)
        asm.fits(code, firmware.data(actual))
        words = [asm.encode(*ins) for ins in code] + [asm.OPS['halt'] << 20]
    if len(words) > 128:
        raise ValueError("image crosses data")
    image = words + [0]*(256-len(words))
    for index, val in firmware.data(actual).items():
        image[255-index//2] |= val << (16*(index%2))
    return image
