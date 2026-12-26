"""Pin-only RTL regression for two simultaneous low-speed USB monitor lanes."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import random
import subprocess

from chip import host
from evals import usb_wire as wire
from experiments import registered_oe as oe
from v2 import usb_monitor as monitor
from v2.physical import ROOT, digest

WORK = ROOT / "build/usb"
RECORD = ROOT / "evidence/usb-monitor.json"
check = oe.require
LEVEL = {"J":1,"K":2,"Z":0,"E":3}


def host_records(samples):
    """Discard idle reads only between records, never a zero payload byte."""
    record = bytearray()
    for byte in samples:
        if not record and not byte:
            continue
        record.append(byte)
        if len(record) == (7 if record[0] & 128 else 5):
            parsed, = host.records(record)
            yield parsed
            record.clear()
    check(not record, "truncated host record")


class Capture:
    def __init__(self, seed=0):
        self.pins = bytearray([1]*48)
        self.expected = []
        self.rng = random.Random(seed)

    def add(self, symbols, expected, period=32, phase=0, skew=0, jitter=0, error=None):
        # The period is rational in chip clocks. Only round absolute edges.
        # A skew of +1 delays D+, -1 delays D-. The timing oracle uses the
        # known edge schedule, not the receiver's sampled bits or algorithm.
        offset = len(self.pins)
        edges = [round(i*period+phase) + self.rng.randint(-jitter,jitter)
                 for i in range(len(symbols)+1)]
        dm, dp = max(0,-skew), max(0,skew)
        waveform = bytearray()
        for symbol,a,b in zip(symbols,edges,edges[1:]):
            waveform.extend([LEVEL[symbol]]*(b-a))
        waveform.extend([1]*64)
        a = bytes([1])*dm + waveform
        b = bytes([1])*dp + waveform
        self.pins.extend((x&1) | (y&2) for x,y in zip(a,b))
        se0 = symbols.index("Z")
        # Mark the actual transition to both-low, including line skew.
        start = offset + dm + 2
        stop = offset + edges[se0]-edges[0] + (dm if symbols[se0-1]=="J" else dp) + 2
        width = offset + edges[-2]-edges[0] + dm + 2 - stop
        self.expected.append((start & 65535,stop & 65535,
                              None if error=="SE0 timeout" else width,expected,error))

    def simulate(self, stalled=False):
        stream = bytearray([0,1,2]*6)
        for data,byte in host.load(monitor.image()):
            stream.extend((byte,1 | data << 7,3))
        first = len(stream)
        self.pins.extend([1]*96)
        records = bytearray(len(self.pins)*3)
        records[0::3] = bytes([0 if stalled else host.READ])*len(self.pins)
        records[1::3] = self.pins
        records[2::3] = bytes([3])*len(self.pins)
        stream.extend(records)
        stop = len(stream)
        for group in range(3):
            stream.extend((host.STATUS + group, 1, 3))
        raw = subprocess.check_output([oe.rtl_exe()], input=stream,timeout=120)
        check(len(raw)==len(stream) and not any(raw[1::3]), "missing samples or active driver")
        status = list(raw[stop+2::3])
        if stalled:
            check(status[0] == 7 and status[1:] == [3,2], "loss flag missing or lane stalled")
            return status
        check(status == [3,3,2], f"lane late, overflow or stopped {status}")
        values = list(host_records(raw[first+2:stop:3]))
        packets = list(monitor.decode(values))
        check(len(packets) == len(self.expected), f"packets {len(packets)} vs {len(self.expected)}")
        for i,(got,want) in enumerate(zip(packets,self.expected)):
            check(got==want, f"packet {i}: {got} != {want}")
        return dict(packets=len(packets), clocks=len(stream)//3, records=len(values),
                    wraps=len(self.pins)//65536, capture_sha256=sha256(raw).hexdigest(),
                    stimulus_sha256=sha256(stream).hexdigest())


def sweep():
    c = Capture(321)
    for period in (32,32/1.015,32/0.985):
        for byte in range(256):
            payload = bytes([byte])
            c.add(wire.wire(payload), ("DATA0",payload), period, (byte%8)/8, byte%3-1, 1)
        for i in range(32):
            payload = bytes([0xff,0x0f,0xfa,0,0x3f,0x7e,i,0xff])
            c.add(wire.token(i, i%16), ("IN",i,i%16), period,i/32,1,1)
            c.add(wire.wire(payload), ("DATA0",payload), period,i/32,-1,1)
            c.add(wire.ack(), ("ACK",),period,i/32,0,1)
    return c


def faults():
    c = Capture()
    def bad(symbols, why):
        c.add(symbols,None,error=why)
        c.add(wire.ack(),("ACK",))  # no reset or reload between packets
    for payload in (b"",b"\xfa",b"\xff"*8):
        bad(wire.wire(payload,bad_crc=True),"CRC16")
        bad(wire.wire(payload,bad_pid=True),"PID")
    for byte,error in [(0xff,"stuff"),(0xfa,"stuff"),(0x0f,"partial")]:
        bad(wire.wire(bytes([byte]),omit_stuff=True), error)
    corrupt = wire.token(0,0)
    # Invert the last NRZI symbol to flip only the last CRC5 bit.
    corrupt[-4] = "J" if corrupt[-4]=="K" else "K"
    bad(corrupt,"CRC5")
    symbols = wire.ack()
    symbols[11] = "E"
    bad(symbols,"SE1")
    bad(wire.ack()[:-3]+list("ZJ"),"SE0 width")
    bad(wire.ack()[:-3]+list("ZZZZJ"),"SE0 timeout")
    bad(wire.wire(bytes(range(9))),"unsupported packet or length")
    return c


def glitch():
    c = Capture()
    for level in (0,2):
        for width in range(1,16):
            c.pins.extend([level]*width+[1]*160)
            c.add(wire.ack(),("ACK",))
    c.pins.extend([0]*160+[1]*160)  # sustained SE0 while idle
    c.add(wire.wire(b""),("DATA0",b""))
    return c


def overlaps():
    # Brief both-low excursions on both differential transition directions.
    # Leave the actual SE0 interval and the first synchronization edge alone.
    c = Capture()
    for width in range(1,13):
        for phase in range(4):
            symbols = wire.ack()
            begin = len(c.pins)
            c.add(symbols, ("ACK",))
            for i in range(1,len(symbols)-3):
                if symbols[i-1] != symbols[i]:
                    at = begin + 32*i - phase
                    c.pins[at:at+width] = bytes(width)
    return c


def sources():
    return {str(p.relative_to(ROOT)):digest(p) for p in
            (Path(__file__),Path(wire.__file__),Path(monitor.__file__),
             ROOT/"chip/host.py",ROOT/"chip/asm.py",ROOT/"tests/pins.cpp")}


def validate(r):
    check(r["rtl"] == sha256(oe.design().encode()).hexdigest() ==
          oe.read(ROOT/"evidence/joint-final.json")["route"]["variant"]["rtl_sha256"]
          and r["sources"] == sources(), "stale USB sources")
    check(r["image"] == sha256(monitor.image()).hexdigest() and r["bytes"] == len(monitor.image()),
          "changed USB image")
    check([r[name]["packets"] for name in ("sweep","faults","glitch","overlaps")] ==
          [1056,28,31,48] and r["sweep"]["wraps"] == 24, "missing packets")
    check(r["stalled_host"] == [7,3,2] and r["faults"]["records"] == 195 and
          r["sweep"]["records"] == 8736, "lost control")


def run():
    wire.selftest()
    WORK.mkdir(exist_ok=True, parents=True)
    binary = monitor.image()
    (WORK/"usb-monitor.bin").write_bytes(binary)
    result = dict(rtl=sha256(oe.design().encode()).hexdigest(), sources=sources(),
                  image=sha256(binary).hexdigest(), bytes=len(binary))
    for case in (glitch, faults, overlaps, sweep):
        result[case.__name__] = case().simulate()
    c = Capture()
    c.add(wire.wire(bytes(range(8))), ("DATA0",bytes(range(8))))
    result["stalled_host"] = c.simulate(stalled=True)
    validate(result)
    oe.save(WORK/"report.json", result)
    return result


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    report = run()
    if args.check:
        check(report == oe.read(RECORD), "USB capture changed")
    print(report["bytes"], "bytes. USB monitor passed 1,056 clean packets, 14 faults and retries,",
          "31 glitch/idle cases, 48 overlaps and the host starvation control.")
