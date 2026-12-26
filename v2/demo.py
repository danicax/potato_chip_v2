"""Compare recorded V1/V2 waveforms or issue live signed requests to frozen V2 RTL."""
from argparse import ArgumentParser

from experiments import registered_oe as oe
from v2 import position
from v2.bench import Wire
from v2.physical import ROOT


def render(byte, gap):
    data = oe.read(ROOT/"evidence/baseline.json")
    rows = []
    for label, source, job in (("V1",data,"xor"), ("V1 early",data,"xor_early"),
                               ("V2",data["v2"],"xor")):
        match = [r for r in source["rows"] if (r["job"],r["value"],r["gap"]) == (job,byte,gap)]
        if len(match) != 1:
            raise ValueError("choose 00 01 53 7f 80 a5 d3 ff and a capture gap of 4 6 8 12")
        r, = match
        # Each character is a physical pin sample, not a latency estimate.
        pins = "".join([v for t,v in r["output_changes"] if t<=clock][-1] for clock in range(16))
        result = "pass" if not r["fail"] else "miss"
        rows.append(f"{label:10}{pins}   {r['first_drive']:2} clocks   {result}")
    return "\n".join([f"Recorded XOR   0x{byte:02X} -> 0x{byte ^ 165:02X}   Z = released",
                      "Clock     0123456789012345   First drive   Frame",
                      "Sample    "+" "*gap+"^",*rows,
                      "Clock 0 is the final request bit. The first reply needs one setup clock."])


def move(values):
    w = Wire(position.profile(False))
    x = 0
    for delta in values:
        if not -64 <= delta <= 63:
            raise ValueError("deltas must be integers from -64 to 63")
        x = (x+delta)&255
        w.send(delta&127,x,4)
    raw = position.simulate(w)
    pins = position.judge(w,raw)
    rows = ["Live V2 RTL     Request   Position   First drive"]
    for delta,t in zip(values,w.transactions):
        answer = sum(((pins[i][0]>>5)&1)<<bit for bit,i in enumerate(t.captures))
        first = next(i-t.start for i in range(t.start,t.end) if pins[i][1]&32)
        rows.append(f"Delta {delta:+3}         0x{t.value:02X}       0x{answer:02X}        {first} clocks")
    return "\n".join(rows)


def main():
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--interactive",action="store_true", help="explore recorded capture points")
    cli.add_argument("--move",type=int,nargs="+",help="signed deltas to run on V2")
    args = cli.parse_args()
    if args.move:
        print(move(args.move))
        return
    print(render(0x53,4))
    if args.interactive:
        print("Try a hex byte (00 01 53 7f 80 a5 d3 ff) and gap (4 6 8 12). Empty input exits.")
        while True:
            try:
                entry = input("byte gap > ").strip()
                if not entry:
                    return
                byte, gap = entry.split()
                print(render(int(byte,16),int(gap)))
            except ValueError as error:
                print(error)
            except EOFError:
                return


if __name__ == "__main__":
    main()
