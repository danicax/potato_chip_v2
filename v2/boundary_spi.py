"""Independent input-sampling shifts and a first-order SPI setup budget."""
from collections import Counter
from dataclasses import replace
from hashlib import sha256

from experiments import registered_oe as oe
from v2 import fast_profiles, spi_modes as spi
from v2.physical import ROOT


def shift(packet, mode, mask):
    """Delay MOSI, SCLK and/or CS by one sample. Keep peer captures fixed."""
    idle = bytes([4 | ((mode // 2) << 1)])
    pads = bytes((v & ~mask) | (prior & mask)
                 for v, prior in zip(packet.pads, idle + packet.pads))
    return replace(packet, pads=pads)


def setup_budget(frames, samples, arrival):
    # The driver records just BEFORE each active edge. A change first
    # observed at index i+1 was launched by chip edge i.
    gap = {"out": None, "oe": None}
    for p, (observed, status) in zip(frames, samples):
        oe.require(status == 3, "bad nominal SPI status")
        data, = observed
        spi.judge(p, data)
        edges = [(i-1, "oe" if data[i-1] == "Z" else "out") for i in range(1, len(data))
                 if data[i] != data[i-1] and data[i] != "Z"]
        for capture in p.samples[8:]:
            launch, k = max(edge for edge in edges if edge[0] < capture)
            gap[k] = min(gap[k] or capture-launch, capture-launch)
    # Reserve up to one full tick for the input sampling phase. All input
    # signals move together here. No stochastic jitter or analog effects.
    left = min((gap[k]-1) * (1000/48) - arrival[k] for k in gap)
    return dict(minimum_ticks=gap, residual_ns={str(t): round(left-t, 3) for t in (0,10,15,20,25,30)})


def run():
    route = oe.read(ROOT / "evidence/joint-final.json")
    oe.require(route["windows"]["variant"]["rtl_sha256"] == sha256(oe.design().encode()).hexdigest()
               and len(route["arrivals_ps"]) == 9, "wrong layout or SDF coverage")
    arrival = {k: max(max(row[f"uio_{k}[3]"]) for row in route["arrivals_ps"])/1000
               for k in ("out", "oe")}
    rows, budgets = [], []
    exe = oe.rtl_exe()
    for period in (6, 8, 10):
        # s13 selects group status for a firmware image. Both profiles use V2.
        design = "s13" if period == 6 else "rules"
        for mode in range(4):
            image = (fast_profiles.spi_image(mode) if period == 6
                     else spi.program("rules", mode, period))
            frames = [spi.packet(mode, v, period) for v in range(256)]
            for mask in range(8):
                trials = [[shift(p, mode, mask)] for p in frames]
                shots = list(spi.capture(design, mode, period, trials, img=image, exe=exe))
                oe.require(len(shots) == 256, "missing SPI captures")
                failures = Counter()
                healthy = wrong = 0
                for p, ([data], status) in zip(frames, shots):
                    healthy += status == 3
                    bits = "".join(data[t] for t in p.samples[8:])
                    wrong += bits != f"{p.command ^ 0xa5:08b}"
                    try:
                        spi.judge(p, data)
                    except ValueError as error:
                        failures[str(error)] += 1
                rows.append(dict(period=period, mode=mode, mask=mask, trials=256,
                                 status_ok=healthy, wrong=wrong, errors=dict(failures)))
                if mask == 0 and period != 6:
                    budgets.append(dict(period=period, mode=mode, **setup_budget(frames, shots, arrival)))
    return dict(arrival_ns=arrival, rows=rows, budgets=budgets)
