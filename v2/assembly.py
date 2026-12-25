"""A bounded assembly subset for users who need a custom reaction handler."""
from arch.machine import assemble, Fault
from arch.latency import fused
from chip import asm
from .builder import compile_profile
from dataclasses import replace

# Request and response functions use the hardware's four ALU encodings.
FN=("add","and","or","xor")
SHAPE={**{f"{side}.{op}":"rx" for side in ("rx","tx","reply") for op in FN},
       "rxif":"rxl","rxld":"rn","replyld":"rn","if":"rcxl","goto":"l",
       **{op:"rx" for op in ("mov","add","sub","or","xor","and")},"set":"rn"}


def encode_handler(source, lanes, has_table):
    """All reachable paths receive once, respond exactly once, then rearm.

    Labels belong to the user program. The entry trampoline at PC 0 sends
    other lanes to a background loop. Branch addresses include that offset.
    """
    try:
        code=assemble(source,(),SHAPE)
    except Fault as err:
        raise ValueError(str(err)) from err
    if not 1 <= len(code) <= 243:
        raise ValueError("handler must have 1..243 instructions")
    words=[]
    successors=[]
    terminals=set()
    for pc,(op,a,cycles) in enumerate(code):
        if cycles!=1:
            raise ValueError("the bounded subset does not allow additional delays")
        receive=op.startswith(("rx.","reply.")) or op in ("rxif","rxld","replyld")
        if receive != (pc==0):
            raise ValueError("receive once at the entry point")
        edges=[pc+1]
        if "." in op:
            side,fn=op.split(".")
            word=fused.alu(fused.TXALU if side=="tx" else fused.RXALU,a[0],fn,a[1],send=side!="rx")
            if side!="rx":
                terminals.add(pc)
        elif op in ("rxld","replyld"):
            if not has_table or a[1]>15:
                raise ValueError("lookup requires a complete table and a four-bit index mask")
            word=fused.rxld(a[0],0,a[1],send=op=="replyld")
            if op=="replyld":
                terminals.add(pc)
        elif op in ("if","rxif","goto"):
            target=a[-1]
            edges=([pc+1] if op!="goto" else [])+[target]
            word=(fused.rxif(a[0],a[1],target+1) if op=="rxif" else
                  asm.encode(op,(*a[:-1],target+1),1))
        else:
            word=asm.encode(op,a,1)
        if pc in terminals:
            # Append a rearm jump that cannot be targeted by a user label.
            edges=[]
        if any(not pc < dest < len(code) for dest in edges):
            raise ValueError("unbounded branch or path without a reply")
        successors.append(edges)
        words.append(word)
    # Translate label addresses to account for the added rearm instructions.
    address=[1+i+sum(t<i for t in terminals) for i in range(len(code))]
    size=len(code)+len(terminals)+4
    if size>248:
        raise ValueError("handler overlaps the table area")
    body=[]
    for pc,(op,a,_) in enumerate(code):
        word=words[pc]
        if op in ("rxif","goto","if"):
            dest=address[a[-1]]
            word=(fused.rxif(a[0],a[1],dest) if op=="rxif" else
                  asm.encode(op,(*a[:-1],dest),1))
        body.append(word)
        if pc in terminals:
            body.append(asm.encode("goto",(1,),1))
    costs={}
    for pc in reversed(range(len(code))):
        costs[pc]=(lanes+max(costs[d] for d in successors[pc]) if successors[pc] else 0)
    reached={0}
    for pc,edges in enumerate(successors):
        if pc not in reached:
            raise ValueError("unreachable code in handler")
        reached.update(edges)
    extra=costs[0]+(max(2,lanes) if code[0][0] in ("rxld","replyld") else 0)
    bg=len(body)+1
    return [asm.encode("if",("B","!=",0,bg),1),*body,
            asm.encode("put",("B",6),1),asm.encode("goto",(bg,),1),
            asm.OPS["halt"]<<20],extra


def compile_assembly(source, *, frame, earliest_capture, lanes=1, rules=None,
                     table=None, variant="extended"):
    """Combine a static front end with a checked, acyclic firmware handler."""
    if rules and rules.route[0]==0:
        raise ValueError("an unconditional hardware rule would hide the handler")
    program=compile_profile(frame,rules,"echo",table,lanes,earliest_capture,variant)
    words,extra=encode_handler(source,lanes,table is not None)
    worst=program.worst_clocks+extra
    if earliest_capture<=worst:
        raise ValueError(f"firmware needs {worst+1} clocks including setup")
    old=program.image[:-(program.code_words*4+3)]
    payload=old+bytes([0,0,len(words)])+b"".join(w.to_bytes(4,"little") for w in words)
    return replace(program,image=payload,code_words=len(words),worst_clocks=worst)
