"""Four-phase asynchronous request/acknowledge, closed loop on two real RTL tops.

REQ rises, the peer waits for ACK low, then drops REQ and waits for ACK
release. No serial clock runs. V2 maps two copies of REQ to sample and
select. The separate skew sweeps deliberately break the equal-path premise.
All times are sampled digital edges, with no analog pad or pull-up model.
"""
from argparse import ArgumentParser
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import select
import subprocess

from chip import cosim
from . import builder, sim

HZ = 48_000_000
ACK = 1 << 3
NAMES = ("s13", "extended", "filtered")
S13 = """listen: loop 4 256
    wait p1 1
    drive p3 0
    wait p1 0
    drive p3 Z
    goto listen"""


def image(name):
    if name == "s13":
        return builder.legacy(cosim.PINS, [S13])
    if name not in NAMES:
        raise ValueError(name)
    filtered = name == "filtered"
    frame = builder.Frame(rx_bits=1, tx_bits=1, select_high=True, open_drain=True,
                          glitch_filter=filtered, timeout=255)
    return builder.compile_profile(frame, builder.Rules(matched=builder.Action(mask=0)),
                                   lanes=1, earliest_capture=6 if filtered else 4).image


def compile_peer(name, rtl=None):
    # This is the standard pre-edge driver, with only stdout buffering
    # disabled. The peer must see this clock before choosing the next one.
    driver = (sim.ROOT / "tests/pins.cpp").read_text()
    anchor = "Vtt_um_lanes dut;"
    if driver.count(anchor) != 1:
        raise ValueError("review the new pin capture driver")
    driver = driver.replace(anchor, "std::setvbuf(stdout, nullptr, _IONBF, 0);\n    " + anchor)
    if rtl is None:
        rtl = cosim.RTL if name == "s13" else sim.RTL
    sources = [*(Path(p).resolve() for p in rtl), sim.RAM]
    key = sha256(driver.encode() + b"".join(p.read_bytes() for p in sources)).hexdigest()[:16]
    work = sim.ROOT / "build/handshake" / key
    exe = work / "Vtt_um_lanes"
    if not exe.exists():
        work.mkdir(exist_ok=True, parents=True)
        path = work / "pins.cpp"
        path.write_text(driver)
        cmd = ["verilator", "--cc", "--exe", "--build", "-j", "2", "--Mdir", str(work),
               "--top-module", "tt_um_lanes", "-Wno-fatal", "-GGROUPS=3",
               *(["-GVARIANT=3"] if name != "s13" else []), *map(str, sources), str(path)]
        with (work / "build.log").open("w") as log:
            result = subprocess.run(cmd, stdout=log, stderr=log)
        if result.returncode:
            raise RuntimeError((work / "build.log").read_text()[-1800:])
    return exe


def decode(out, oe):
    if oe & ~ACK:
        raise ValueError("unexpected pin owner")
    if out & oe:
        raise ValueError("actively drove an open-drain line high")
    return bool(oe & ACK)


class Peer:
    def __init__(self, name, process, code=None, secondary=True):
        self.name, self.process = name, process
        self.t, self.status = 0, 0
        self.history = [False, False]
        self.ack = False
        self.rise_skew = self.fall_skew = 0
        self.code = image(name) if code is None else code
        self.secondary = secondary

    def tick(self, req=False, *, ui=0, data=0, ctl=3):
        # Positive skew means that SELECT trails CK, negative the reverse.
        skew = self.rise_skew if req else self.fall_skew
        ck = self.history[skew] if skew < 0 else req
        cs = self.history[-skew] if skew > 0 else req
        if not self.secondary:
            ck, cs = req, False
        self.history = [self.history[-1], req]
        pads = (int(not self.ack) << 3) | (cs << 2) | (ck << 1) | (data << 7)
        self.process.stdin.write(bytes((ui, pads, ctl)))
        if not select.select([self.process.stdout], [], [], 10)[0]:
            raise RuntimeError("pin driver stopped responding")
        raw = self.process.stdout.read(3)
        if len(raw) != 3:
            raise RuntimeError("incomplete pin capture")
        out, oe, self.status = raw
        self.ack = decode(out, oe)
        self.t += 1
        return self.ack

    def boot(self):
        self.rise_skew = self.fall_skew = 0
        self.tick(ctl=2)  # Before this edge the previous transfer may still own ACK.
        if any(self.tick(ctl=2) for _ in range(3)):
            raise ValueError("drive during reset")
        for word in [0, 0x10, *(0x100 | b for b in self.code), 2, *([0] * 16)]:
            if self.tick(ui=word & 255, data=word >> 8):
                raise ValueError("unsolicited acknowledgement during boot")
        if self.tick(ui=0x70 if self.name == "s13" else 0x77):
            raise ValueError("predrive")
        bad = self.status & 28 if self.name == "s13" else self.status != 3
        if bad:
            raise ValueError(f"startup status {self.status}")


@contextmanager
def peer(name, *, rtl=None, code=None, secondary=True):
    proc = subprocess.Popen([compile_peer(name, rtl)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
    try:
        yield Peer(name, proc, code, secondary)
    finally:
        proc.stdin.close()
        proc.stdout.close()
        if proc.wait(timeout=10) != 0:
            raise RuntimeError("pin driver error")


class Violation(ValueError):
    pass


def transfer(tick, hold=1, idle=1):
    """Never withdraw REQ before ACK. Each peer reaction costs at least one tick."""
    if min(hold, idle) < 1:
        raise ValueError("the peer must observe a result before changing REQ")

    def until(req):
        for i in range(16):
            if tick(req) == req:
                if i < 3:  # synchronizers plus at least one output register
                    raise Violation("premature_ack" if req else "premature_release")
                return i
        raise Violation("missing_ack" if req else "missing_release")

    up = until(True)
    for _ in range(hold-1):
        if not tick(True):
            raise Violation("release_without_withdrawal")
    down = until(False)
    for _ in range(idle-1):
        if tick(False):
            raise Violation("unsolicited_ack")
    return up, down


def trial(p, *, rise=0, fall=0, count=1, hold=1, idle=1):
    p.boot()
    p.rise_skew, p.fall_skew = rise, fall
    start = p.t
    measurements, error = [], None
    try:
        for _ in range(count):
            measurements.append(transfer(p.tick, hold, idle))
        if any(p.tick() for _ in range(10)):
            raise Violation("unsolicited_ack")
    except Violation as exc:
        error = str(exc)
    clocks = p.t - start - (10 if error is None else 0)
    p.tick(ui=0x70 if p.name == "s13" else 0x77)
    if p.name == "s13" and p.status & 28:
        raise ValueError("firmware diagnostic")
    if p.name != "s13" and (p.status & ~0x60) != 3:
        raise ValueError(f"unexpected status {p.status}")
    expired = p.name != "s13" and bool(p.status & 32)
    if expired and not error:
        error = "inactivity_timeout"
    row = dict(rise_skew=rise, fall_skew=fall, hold=hold, idle=idle, requested=count,
               completed=len(measurements), wire_failure=error, status=p.status,
               serial_abort=p.name != 's13' and bool(p.status & 64))
    if measurements:
        row.update(worst_assert=max(u for u,_ in measurements),
                   worst_release=max(d for _,d in measurements))
    if not error:
        if clocks != sum(up + down + hold + idle for up, down in measurements):
            raise ValueError("inconsistent timing")
        row.update(period_clocks=clocks/count, rate_hz=round(HZ*count/clocks))
    return row


def reset_cases(p):
    results = []
    for ctl in (1, 2):  # deselect or active-low reset
        for stage in ("pending", "driving"):
            p.boot()
            if stage == "pending":
                if p.tick(True):
                    raise ValueError("early ACK")
            elif not any(p.tick(True) for _ in range(16)):
                raise ValueError("no ACK before reset")
            before = p.tick(True, ctl=ctl)
            if before != (stage == "driving"):
                raise ValueError("unexpected pre-reset drive")
            if any(p.tick(True, ctl=ctl) for _ in range(3)) or any(p.tick() for _ in range(12)):
                raise ValueError("stale drive after reset or deselection")
            p.boot()
            up, down = transfer(p.tick)
            results.append(dict(control="deselect" if ctl == 1 else "reset",
                                stage=stage, released_next_edge=True, reloaded=[up, down]))
    return results


def withdrawn(p, width):
    # Deliberately violates the peer contract. A late pulse is a real risk
    # for a peer that retracts REQ before the receiver has observed it.
    p.boot()
    driven = [t for t in range(24) if p.tick(t < width)]
    if p.ack:
        raise ValueError("stuck after withdrawn request")
    return dict(width=width, ack_low_at=driven, after_withdrawal=any(t >= width for t in driven))


def measure(name, *, rtl=None, code=None, secondary=True):
    """Pass a custom V2 source list and image to compare a one-pin REQ experiment."""
    with peer(name, rtl=rtl, code=code, secondary=secondary) as p:
        fastest = trial(p, count=513)  # two 256-iteration S13 loop rollovers
        if fastest["wire_failure"]:
            raise ValueError(fastest)
        skew = []
        if secondary:
            skew = [trial(p, rise=r, fall=f, count=16)
                    for r in (-1, 0, 1) for f in (-1, 0, 1)]
            skew.append(trial(p, rise=2, count=16))
        holds = [trial(p, hold=h, idle=4) for h in (1, 3, 17, 240, *range(249, 257), 512)]
        resets = reset_cases(p)
        withdrawn_cases = [withdrawn(p, width) for width in (1, 2)]
        high = max(r["hold"] for r in holds if not r["wire_failure"])
        duplicate = secondary and name != "s13"
        return dict(design=name, image_bytes=len(p.code), required_signal_pads=3 if duplicate else 2,
                    sample_input=1, secondary_request_input=2 if duplicate else None,
                    ignored_data_input=None if name=="s13" else 0, output=3, fastest=fastest,
                    skew=skew, holds=holds, longest_wire_hold_tested=high,
                    reset=resets, withdrawn=withdrawn_cases)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    inputs = [*cosim.RTL, *sim.RTL, sim.RAM, sim.ROOT / "tests/pins.cpp",
              Path(builder.__file__), Path(__file__)]
    hashes = lambda: {str(p.relative_to(sim.ROOT)): sha256(p.read_bytes()).hexdigest()
                      for p in inputs}
    sources = hashes()
    rows = [measure(n) for n in NAMES]
    if hashes() != sources:
        raise RuntimeError("sources changed during measurement")
    report = dict(hz=HZ, level="closed-loop Verilator RTL, pre-edge digital pin samples",
                  active_firmware_lanes=1, groups=3, sources=sources, rows=rows,
                  protocol="REQ high, ACK low, REQ low, ACK high by release. Open-drain ACK with ideal pull-up.",
                  timing="Fastest tested rate with one peer cycle after each observed ACK edge. No pad, RC or analog delay.",
                  skew="Positive skew delays SELECT relative to CK. Negative delays CK. Each edge varies independently.",
                  limits=[
                      "V2 fans one REQ to two pins, and reserves an unused data input. Keep it stable for the filtered mode.",
                      "A completed wire handshake ends the serial frame without a reply capture. V2 sets sticky abort (status 0x43).",
                      "The V2 inactivity counter limits REQ hold. A timed-out release never qualifies as a normal transfer.",
                      "A request must stay high until ACK. Withdrawn-pulse tests deliberately violate this contract."])
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    for row in rows:
        print(row["design"], row["fastest"], "longest hold tested without timeout",
              row["longest_wire_hold_tested"])


if __name__ == "__main__":
    main()
