"""Compile and independently check a bounded G3 handler and external pin contract."""
from argparse import ArgumentParser
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from chip import asm
from .assembly import compile_assembly
from .builder import Frame, example
from .physical import ROOT
from .tool import timing

JOINT = ROOT/"evidence/joint-final.json"
RTL = "981e318ab83d54f05554b6b02733afff0e1f89c9ef8109c9a5a9e4b16f28073a"
LAYOUT = "73a721944fd627c33a3baaba418bdbbeda231ccd0321cfc33bd29dd9a6139abe"
TICK = Fraction(10**12,48_000_000)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def analyze(raw):
    """Derive the issue bound from loaded bytes, without trusting Program metadata."""
    require(isinstance(raw,bytes) and len(raw)>=28 and raw[:5]==bytes([32,0,1,0,0])
            and raw[5] in (0,1,3) and raw[6:9]==bytes([48,0,4]),"unsupported image header")
    lanes = raw[5]+1
    flags = int.from_bytes(raw[9:12],"little")
    frame = Frame(tuple((flags>>i)&7 for i in (0,3,6,9)),1+((flags>>12)&15),
                  1+((flags>>16)&7), *(bool(flags>>i & 1) for i in range(19,24)),timeout=raw[24])
    require(frame.encode()==flags and raw[21]<128 and raw[22:24]==bytes(2),"reserved profile bit")
    armed = bool(raw[21]&64)
    for i in (13,15):
        require(not raw[i]&~raw[i+1],"impossible predicate")
    table = raw[25:28]==bytes([0,248,8])
    require(table or not (armed and raw[21]&36),"missing lookup table")
    pos = 60 if table else 25
    require(len(raw)>=pos+3 and raw[pos:pos+2]==bytes(2),"unrecognized memory section")
    count = raw[pos+2]
    pos += 3
    require(6<=count<=248 and len(raw)==pos+4*count,"truncated or extra image sections")
    w = [int.from_bytes(raw[i:i+4],"little") for i in range(pos,len(raw),4)]
    end = count-3
    require(w[0]==asm.encode("if",("B","!=",0,end),1) and w[end:]==[
        asm.encode("put",("B",6),1),asm.encode("goto",(end,),1),48<<20],
        "unsafe dispatch or background loop")
    visited = set()

    @lru_cache(None)
    def walk(pc):
        require(1<=pc<end, "handler falls through or jumps outside program")
        visited.add(pc)
        word = w[pc]
        op = word>>20 & 63
        target = ((word>>26)<<2) | (word>>12 & 3)
        branch = op in (16,17,18,19,20,21,43)
        require(op in (0,1,2,3,4,5,14,41,42,43,44) or branch,"unbounded opcode")
        require((op in (41,43,44))==(pc==1),"handler must receive once at entry")
        require((word>>18 & 3)!=3 and (branch or word>>26==0),"invalid register or instruction delay")
        if op==44:
            require(table and (word>>16 & 3)==3 and word&255<16,"unbounded SRAM address")
        load = max(lanes,2) if op==44 else 0
        if op in (41,42,44) and word & 0x4000:
            # Ordinary generated terminal, or the extra MOV of the register handler.
            after = pc+1
            if after<end and w[after]==asm.encode("mov",("B","A"),1):
                visited.add(after)
                after += 1
            require(after<end and w[after]==asm.encode("goto",(1,),1),"reply does not rearm")
            visited.add(after)
            return load,[pc],(after-pc+1)*lanes,1
        dest = [] if op==21 else [pc+1]
        if branch:
            require(target>pc,"backward branch before reply")
            dest.append(target)
        branches = [walk(d) for d in set(dest)]
        cost,path,_,_ = max(branches,key=lambda b:(b[0],b[1]))
        return (load+lanes+cost,[pc]+path,max(b[2] for b in branches),
                sum(b[3] for b in branches))

    cost,path,rearm,paths = walk(1)
    require(visited==set(range(1,end)), "unreachable or bypassed handler words")
    base = 3+2*int(frame.glitch_filter)
    fallback = not armed or raw[14]!=0
    wait = lanes-1+cost if fallback else 0
    require(wait<=raw[12],f"mailbox budget {raw[12]} < required {wait}")
    gap = raw[12]+base+1
    require(gap<frame.timeout,"capture interval reaches watchdog")
    return frame,dict(lanes=lanes,base=base,first_ticks=gap,worst_clocks=base+wait,
                      firmware_reachable=fallback,reply_paths=paths,slowest_pcs=path,
                      mailbox_needed=wait,rearm_ticks=rearm,image_sha256=sha256(raw).hexdigest())


def certify(raw,period,board):
    """Bound all independent extrema. Use exact rational ps until rounding slack down."""
    frame,code = analyze(raw)
    ranges = ("clock_in","data_in","select_in","data_out","enable_out")
    scalars = ("peer_setup","peer_hold","aperture","jitter","release_limit","pullup")
    require(type(board)==dict and set(board)==set(ranges+scalars),"wrong board fields")
    for key in ranges:
        pair = board[key]
        require(type(pair)==list and len(pair)==2 and all(type(x)==int for x in pair)
                and 0<=pair[0]<=pair[1],f"invalid {key} interval")
    for key in scalars:
        require(type(board[key])==int and board[key]>=0,"invalid "+key)
    require(not frame.open_drain or board["pullup"]>0,"open drain needs a pull-up bound")
    require(type(period)==int and period>=2 and period%2==0,"period must be positive and even")
    half,base,gap = period//2, code["base"],code["first_ticks"]
    require(half>=base+1 or frame.tx_bits==1,"insufficient following-bit setup")
    content = JOINT.read_bytes()
    require(sha256(content).hexdigest()==LAYOUT,"unreviewed checkpoint timing report")
    joint = json.loads(content)
    require(joint["route"]["variant"]["rtl_sha256"]==RTL and len(joint["arrivals_ps"])==9,
            "wrong layout or incomplete output timing")
    pin = frame.pins[3]
    def delays(net,external):
        seq = [v for row in joint["arrivals_ps"] for v in row[f"uio_{net}[{pin}]"]]
        require(len(seq)==18 and min(seq)>0,"incomplete path delays")
        a,b = board[external]
        return [min(seq)+a,max(seq)+b]
    data = delays("out","data_out")
    oe = delays("oe","enable_out")
    first = max(data[1],oe[1])
    following = data[1]
    if frame.open_drain:
        first = following = first+board["pullup"]
    c0,c1 = board["clock_in"]
    d0,d1 = board["data_in"]
    s0,s1 = board["select_in"]
    guard = 2*board["jitter"]
    # A transition near a chip edge can be registered on either side.
    # Charge both endpoints for two input edges, one for input-to-peer.
    incoming = guard + 2*board["aperture"]
    outward = guard + board["aperture"]
    filtered = int(frame.glitch_filter)
    # The peer asserts CS half a cell before the first sample. Data changes
    # on opposite edges. Hold the last bit unchanged through the first reply.
    # Reserve one tick for an arbitrary sampling phase and another for filtering.
    settle = (1+filtered)*TICK + incoming
    leading = min(half,gap//2)
    longest = max(half,gap-leading)
    # Select and clock both return to idle half a cell after the final
    # capture. The filter needs two identical *tuples*, even for release.
    release_in = max(s1,c1) if filtered else s1
    margin = {
        "clock_pulse": leading*TICK-(c1-c0)-settle,
        "input_setup": half*TICK+c0-d1-incoming-filtered*TICK*2,
        "input_hold": half*TICK+d0-c1-settle,
        "select_lead": half*TICK+c0-s1-settle,
        "select_trail": half*TICK+s0-c1-settle,
        "first_setup": (gap-code["worst_clocks"])*TICK-c1-first-outward-board["peer_setup"],
        "peer_hold": (half+base-1)*TICK+min(c0,s0)+min(data[0],oe[0])-outward-board["peer_hold"],
        "release": board["release_limit"]-release_in-base*TICK-oe[1]-outward,
        "watchdog": (frame.timeout-longest-1)*TICK
                    -max(c1-c0,s1-c0,c1-s0)-incoming,
    }
    if frame.tx_bits>1:
        margin["following_setup"] = (half-base)*TICK-c1-following-outward-board["peer_setup"]
    # Fail closed if the filter might not see the opposite edge in the reply gap.
    if filtered:
        margin["filter_window"] = (leading-2)*TICK-(c1-c0)-incoming
    slack = {k:int(v//1) for k,v in margin.items()}
    failed = [f"{k} {v} ps" for k,v in slack.items() if v<0]
    require(not failed,"negative margin: "+", ".join(failed))
    return dict(schema=1,rtl=RTL,layout_sha256=LAYOUT,
                period_ticks=period,contract_ps=board,chip_hz=48_000_000,
                idle_ticks=max(12,code["rearm_ticks"])+1+(release_in-min(s0,c0)+incoming)//TICK,
                data_path_ps=data,enable_path_ps=oe,slack_ps=slack,**code)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("program",help="named profile, bounded .asm, or existing .bin")
    p.add_argument("--board",required=True,type=Path)
    p.add_argument("--output",type=Path,help="emitted binary for a source profile")
    p.add_argument("--period",type=int,default=10)
    p.add_argument("--gap",type=int)
    p.add_argument("--lanes",type=int,choices=(1,2,4))
    p.add_argument("--verify",type=Path,help="recompute and compare a saved certificate")
    a = p.parse_args()
    if a.program.endswith(".bin"):
        if a.output or a.gap is not None or a.lanes is not None:
            p.error("existing binaries supply their own image settings")
        raw = Path(a.program).read_bytes()
    else:
        if a.program.endswith(".asm"):
            prog = compile_assembly(Path(a.program).read_text(),frame=Frame(),lanes=a.lanes or 4,
                                    earliest_capture=24 if a.gap is None else a.gap)
        else:
            require(a.program in ("echo","state","xor","lookup","mixed","register"),"unknown profile")
            prog = example(a.program,lanes=a.lanes or 4,earliest_capture=a.gap)
        timing(prog,a.period)
        raw = prog.image
    result = certify(raw,a.period,json.loads(a.board.read_text()))
    if a.verify:
        require(json.loads(a.verify.read_text())==result,"stale timing certificate")
    if a.output:
        a.output.parent.mkdir(parents=True,exist_ok=True)
        a.output.write_bytes(raw)
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError) as err:
        raise SystemExit(f"timing certificate refused: {err}") from err
