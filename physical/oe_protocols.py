"""Gate-level regression of the ordinary-firmware SPI and handshake programs."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import subprocess

from experiments import registered_oe as oe
from physical import release
from v2 import fast_profiles as fw, spi_modes as spi, io_regression
from v2.physical import ROOT, digest

check = oe.require


def vectors():
    stream, packets, acknowledgements, probes = bytearray(), [], [], []

    def tick(pads, ui=0, ctl=3, clocks=1):
        stream.extend(bytes((ui, pads, ctl))*clocks)

    def boot(image, idle):
        tick(idle, ctl=2, clocks=4)
        tick(idle)
        tick(idle, 0x10)
        for b in image:
            tick(idle | 128, b)
        tick(idle, 2)
        tick(idle, clocks=16)

    def status(idle):
        for command, expected in ((0x70, 3), (0x77, 0)):
            probes.append((len(stream)//3, expected))
            tick(idle, command)

    for mode in range(4):
        idle = (mode // 2 << 1) | 4
        boot(fw.spi_image(mode), idle)
        for cut in range(1, 17):
            for phase in range(4):
                x = (73*cut + 61*phase) % 256
                for p in (spi.packet(mode, x, 6, count=cut, phase=phase), spi.packet(mode, x^255, 6)):
                    packets.append((len(stream)//3, p))
                    for pad in p.pads:
                        tick(pad)
        status(idle)
    for filtered in (False, True):
        delay = 9 if filtered else 4
        boot(fw.ack_image(filtered), 8)
        for count, hold in ((64, 1), (1, 512)):
            for _ in range(count):
                start = len(stream)//3
                # Sample the pulled-up ACK pin just before each clock.
                tick(10, clocks=delay+1)
                tick(2, clocks=hold-1)
                tick(0, clocks=delay+1)
                end = len(stream)//3
                acknowledgements.append((start, delay, end))
        tick(8, clocks=12)
        status(8)
    return stream, packets, acknowledgements, probes


def run(net, work):
    work.mkdir(exist_ok=True, parents=True)
    stream, frames, requests, probes = vectors()
    reference = io_regression.observe(stream)
    (work/"input").write_text("".join(f"{a:02x}{b:02x}{c:02x}\n"
        for c, b, a in zip(stream[::3], stream[1::3], stream[2::3])))
    subprocess.run(["iverilog", "-g2012", "-s", "gatecheck", "-o", "check", ROOT/"tests/gatecheck.sv",
                    *release.CELLS, release.RAM, net], cwd=work, check=True, timeout=180)
    subprocess.run(["vvp", "check"], cwd=work, check=True, timeout=360)
    lines = (work/"out").read_text().splitlines()
    check(len(lines)*3 == len(stream), "truncated protocol replay")
    pins = ["Z"]
    for t, row in enumerate(lines[1:], 1):
        data, en, _ = row.split()
        value, mask = int(data, 2), int(en, 2)
        check(mask in (0, 8) and (value, mask) == (reference[3*t] & mask, reference[3*t+1]),
              f"firmware gate mismatch at {t}")
        pins.append("Z" if not mask else str(value >> 3))
    for t, expected in probes:
        check(int(lines[t].split()[2], 2) == reference[t*3+2] == expected, "bad firmware status")
    for t, p in frames:
        spi.judge(p, "".join(pins[t:t+len(p.pads)]))
    for start, delay, end in requests:
        check("".join(pins[start:end]) == "Z"*delay + "0"*(end-start-delay-1) + "Z",
              "handshake duration or open drain mismatch")
    data = dict(clocks=len(lines), packets=len(frames), requests=len(requests),
                status_queries=len(probes), netlist_sha256=digest(net),
                stimulus_sha256=sha256(stream).hexdigest(), output_sha256=digest(work/"out"))
    oe.save(work/"firmware-gates.json", data)
    print(data)
    return data


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("net", type=Path)
    cli.add_argument("work", type=Path)
    args = cli.parse_args()
    run(args.net.resolve(), args.work.resolve())
