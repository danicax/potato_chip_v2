"""Test the same SPI and two-wire firmware images on both G3 implementations."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from pathlib import Path

from experiments import registered_oe as oe
from v2 import fast_profiles as fw, handshake as hs, sim, spi_modes as spi
from v2.physical import ROOT, digest, fixed_rtl

WORK = ROOT / "build/fast-profiles"
check = oe.require
HOLDS = (1, 3, 17, 255, 256, 512, 4097, 65540)


def source_paths():
    files = [Path(__file__), Path(fw.__file__), Path(hs.__file__), Path(spi.__file__),
             Path(sim.__file__), ROOT/"v2/baseline.py", ROOT/"v2/builder.py", ROOT/"chip/asm.py",
             ROOT/"tests/pins.cpp", sim.RAM]
    return {str(p.resolve().relative_to(ROOT)): digest(p) for p in files}


def inputs():
    return dict(sources=source_paths(), rtl=dict(original=sha256(fixed_rtl("extended", 3).encode()).hexdigest(),
                registered=sha256(oe.design().encode()).hexdigest()),
                spi=[sha256(fw.spi_image(i)).hexdigest() for i in range(4)],
                ack=[sha256(fw.ack_image(f)).hexdigest() for f in (False, True)])


def spi_trials(exe, mode, *, full):
    img = fw.spi_image(mode)
    # 's13' selects the ordinary firmware status byte. The simulator executable
    # is always passed explicitly and contains a V2 implementation.
    clean = spi.run_mode("s13", mode, 6, 0, full=False, all_values=full, img=img, exe=exe)
    abort = spi.aborts("s13", mode, period=6, img=img, exe=exe)
    check(clean["total"] == clean["passed"] and clean["latency_histogram"] ==
          {4 - (mode & 1): clean["total"]}, "SPI6 timing")
    check(abort["passed"] == abort["total"] == 60, "SPI6 retry")
    if not full:
        return
    # Every bit boundary, command and start offset. No reset between
    # interrupted packets and their retries. Cross 16-bit clock rollover.
    count = 0
    for phase in range(4):
        frames = [p for cut in range(1, 16) for x in range(256)
                  for p in (spi.packet(mode, x, 6, count=cut, phase=phase),
                            spi.packet(mode, 255-x, 6))]
        (observed, status), = spi.capture("s13", mode, 6, [frames], exe=exe, img=img)
        check(len(frames) == len(observed) == 7680 and status == 3, "truncated SPI stream")
        for p, raw in zip(frames, observed):
            spi.judge(p, raw)
        count += len(frames)//2
    # Do not let a checker calibrated only on long runs of one bit approve
    # this image for a pausing clock or the serial engine for a short period.
    paused = spi.run_mode("s13", mode, 6, 6, full=False, img=img, exe=exe)
    unsafe = spi.run_mode("rules", mode, 6, 0, full=False, all_values=True, exe=exe)
    check(unsafe["passed"] < unsafe["total"] and paused["passed"] < paused["total"],
          "lost unsafe controls")
    return dict(mode=mode, bytes=len(img), clean=clean["passed"], worst=clean["worst"],
                restarts=abort["passed"], uninterrupted_retries=count,
                unsafe_serial_misses=unsafe["total"] - unsafe["passed"],
                paused_misses=paused["total"] - paused["passed"])


def handshake_trials(rtl, filtered):
    image = fw.ack_image(filtered)
    delay = 9 if filtered else 4
    with hs.peer("s13", code=image, secondary=False, rtl=rtl) as peer:
        stream = hs.trial(peer, count=513)
        for hold in HOLDS:
            result = hs.trial(peer, hold=hold)
            for row in (stream, result):
                check(row["completed"] == row["requested"] and row["status"] == 3
                      and row["wire_failure"] is None and row["worst_assert"] ==
                      row["worst_release"] == delay, "bad REQ/ACK")
            check(not peer.tick(ui=0x77) and peer.status == 0, "unexpected serial status")
        resets = hs.reset_cases(peer)
        check(len(resets) == 4 and all(r["reloaded"] == [delay, delay] for r in resets),
              "recovery failed")
        idle, active = [], []
        for width in (1, 2, 3, 4):
            idle.append(hs.withdrawn(peer, width)["after_withdrawal"])
            peer.boot()
            check(any(peer.tick(True) for _ in range(16)), "missing ACK")
            levels = [peer.tick(t >= width) for t in range(40)]
            active.append(not all(levels))
        check(idle == active == ([False, False, False, True] if filtered else [True]*4),
              "unexpected glitch response")
        return dict(filtered=filtered, bytes=len(image), consecutive=stream["completed"],
                    latency=delay, status=stream["status"], serial_status=0, holds=list(HOLDS),
                    resets=len(resets), withdrawal_pulse=idle, hold_interrupted=active)


def registered_source():
    WORK.mkdir(parents=True, exist_ok=True)
    path = WORK/"registered.sv"
    path.write_text(chr(96)+"define SIM\n"+oe.design())
    return [path]


def validate(report):
    check(report["inputs"] == inputs() and report["hz"] == 48000000, "profile inputs changed")
    rows = report["results"]
    check(set(rows) == {"original", "registered"} and rows["original"] == rows["registered"],
          "registered design changed a protocol")
    r = rows["registered"]
    check([x["mode"] for x in r["spi"]] == list(range(4)) and
          all(x["bytes"] == len(fw.spi_image(x["mode"])) and x["clean"] == 1024 and
              x["worst"] == 4-(x["mode"] & 1) and x["restarts"] == 60 and
              x["uninterrupted_retries"] == 15360 and x["unsafe_serial_misses"] == 1016
              and x["paused_misses"] == 28 for x in r["spi"]), "incomplete SPI6")
    check([x["filtered"] for x in r["ack"]] == [False, True], "missing handshake mode")
    for x in r["ack"]:
        filt = x["filtered"]
        check(x["bytes"] == len(fw.ack_image(filt)) and x["consecutive"] == 513
              and x["latency"] == (9 if filt else 4) and x["holds"] == list(HOLDS)
              and x["resets"] == 4 and x["status"] == 3 and x["serial_status"] == 0
              and x["hold_interrupted"] == x["withdrawal_pulse"] ==
              ([False]*3+[True] if filt else [True]*4), "handshake regression")


def run():
    record = dict(inputs=inputs(), hz=48000000, results={})
    for name, rtl, exe in (("registered", registered_source(), oe.rtl_exe()),
                           ("original", sim.RTL, sim.build())):
        rows = dict(spi=[], ack=[])
        for i in range(4):
            rows["spi"].append(spi_trials(exe, i, full=True))
            print(name, rows["spi"][-1], flush=True)
        for filtered in (False, True):
            rows["ack"].append(handshake_trials(rtl, filtered))
            print(name, rows["ack"][-1], flush=True)
        record["results"][name] = rows
    validate(record)
    return record


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=WORK/"profiles.json")
    args = parser.parse_args()
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    oe.save(args.output, result)
