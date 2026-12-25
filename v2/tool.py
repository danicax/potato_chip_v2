"""Generate ready-to-load V2 images and reject peer timing mismatches."""
from argparse import ArgumentParser
import json
from pathlib import Path
from .assembly import compile_assembly
from .builder import VARIANTS, Frame, example, bounded
from .challenge import tidal


def timing(program, period, inward=0, outward=0):
    """Whole-clock model with one setup clock for the peer."""
    # Checked images start with the pin settings and the immutable profile.
    # On the routed mux, a pre-enabled firmware output can briefly drive
    # the engine-owned pin during START even when both samples show high-Z.
    raw = program.image
    if (len(raw) < 25 or raw[:3] != bytes((0x20,0,1)) or raw[6:9] != bytes((0x30,0,4))
            or int.from_bytes(raw[9:12],"little") != program.frame.encode()):
        raise ValueError("image framing does not match its timing profile")
    # The group-zero schedule, response budget and inactivity watchdog
    # live outside the low 24 framing bits. Each can invalidate the estimate.
    base = 3 + 2 * int(program.frame.glitch_filter)
    if ((raw[5] & 3) + 1 != program.lanes or raw[24] != program.frame.timeout
            or raw[12] + base + 1 != program.earliest_capture):
        raise ValueError("image timing settings do not match the declared program")
    if raw[4] & (1 << program.frame.pins[3]):
        raise ValueError("firmware must leave the reply pin disabled at START")
    for x in (inward,outward):
        bounded(x,255,"wire delay")
    if type(period) is not int or period<2 or period%2:
        raise ValueError("use an even serial bit period in clocks")
    # Even a single reply bit needs a recognized request and capture edge.
    # The filter accepts a new tuple only after two consecutive samples.
    if program.frame.glitch_filter and period//2 < 2:
        raise ValueError("filtered clock needs at least two samples per half-period")
    first=program.earliest_capture-program.worst_clocks-inward-outward
    next_bit=period//2-3-2*int(program.frame.glitch_filter)-inward-outward
    if first<1 or (program.frame.tx_bits>1 and next_bit<1):
        raise ValueError(f"insufficient peer setup, first {first}, following {next_bit} clocks")
    if period//2>=program.frame.timeout:
        raise ValueError("serial half-period reaches inactivity watchdog")
    return dict(**program.report(),half_period=period//2,return_setup=first,
                following_setup=next_bit if program.frame.tx_bits>1 else None)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("program",help="echo, xor, state, register, lookup, mixed, tidal or a .asm file")
    p.add_argument("--variant",choices=VARIANTS,default="extended")
    p.add_argument("--lanes",type=int,choices=(1,2,4),default=4)
    p.add_argument("--gap",type=int,help="minimum clocks before the peer captures the first reply")
    p.add_argument("--period",type=int,default=8,help="normal clocks per serial bit")
    p.add_argument("--inward",type=int,default=0)
    p.add_argument("--outward",type=int,default=0)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.program.endswith(".asm"):
        program=compile_assembly(Path(a.program).read_text(),frame=Frame(),lanes=a.lanes,
            earliest_capture=24 if a.gap is None else a.gap,variant=a.variant)
    elif a.program=="tidal":
        if a.variant!="extended" or a.lanes!=4 or a.gap not in (None,4):
            p.error("the independent tidal image uses Extended, four lanes and a four-clock gap")
        program=tidal().program
    elif a.program in ("echo","xor","state","register","lookup","mixed"):
        program=example(a.program,a.variant,a.lanes,a.gap)
    else:
        p.error("unknown example or assembly file")
    report=timing(program,a.period,a.inward,a.outward)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_bytes(program.image)
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
