"""Localize OpenROAD detailed routing markers. Counts are not a DRC waiver."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import re


def markers(text):
    lines = iter(line.strip() for line in text.splitlines() if line.strip())
    for line in lines:
        kind = re.fullmatch(r"violation type: (.+)", line)
        sources = re.fullmatch(r"srcs: (.+)", next(lines, ""))
        box = re.fullmatch(
            r"bbox = \(([-\d.]+), ([-\d.]+)\) - \(([-\d.]+), ([-\d.]+)\) on Layer ((?:Top)?(?:Metal|Via)\d+)",
            next(lines, ""))
        if not (kind and sources and box):
            raise ValueError("unrecognized or partial marker starting at " + line)
        x0, y0, x1, y1 = map(float, box.groups()[:4])
        if x1 < x0 or y1 < y0:
            raise ValueError("reversed box")
        yield kind[1], sources[1].split(), box[5], ((x0+x1)/2, (y0+y1)/2)


def summarize(text, tile=50):
    """Count a marker once, even if a source net appears more than once."""
    if tile <= 0:
        raise ValueError("expected positive tile size")
    counts, tiles, signals = Counter(), Counter(), Counter()
    for kind, sources, layer, (x, y) in markers(text):
        counts[kind + " " + layer] += 1
        tiles[int(x//tile)*tile, int(y//tile)*tile] += 1
        signals.update(sorted({s[4:] for s in sources if s.startswith("net:") and s not in
                               ("net:VGND", "net:VPWR")}))
    return dict(total=sum(counts.values()), by_layer=dict(counts), tile_um=tile,
                busiest_tiles=[[x, y, count] for (x, y), count in tiles.most_common(8)],
                distinct_signals=len(signals), busiest_signals=dict(signals.most_common(10)))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("reports", type=Path, nargs="+")
    cli.add_argument("--tile", type=int, default=50, help="tile width in micrometres")
    args = cli.parse_args()
    for report in args.reports:
        print(report.name, json.dumps(summarize(report.read_text(), args.tile)))
