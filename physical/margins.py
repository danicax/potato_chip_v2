"""Audit endpoint coverage and the first loss of timing margin at 48 MHz."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import math
from pathlib import Path
import re

from physical import oe_margin_sta as sta, pin_windows as pw
from physical.loads import require
from v2.physical import ROOT, digest


def read(path):
    return json.loads(path.read_text())


def sha(text):
    return sha256(text.encode()).hexdigest()


def endpoints(block, delay, count=3333):
    lines = block.strip().splitlines()
    require(len(lines) == 4 + count and lines[2].split() == ["Startpoint", "Endpoint", "Slack"]
            and set(lines[3]) == {"-"}, "truncated endpoint report")
    first = re.fullmatch(r"worst slack "+delay+r" (-?\d+\.\d+)", lines[0])
    total = re.fullmatch(r"tns "+delay+r" (-?\d+\.\d+)", lines[1])
    require(first and total, "missing slack or TNS")
    worst, tns = float(first[1]), float(total[1])
    paths = {}
    for line in lines[4:]:
        path = re.fullmatch(r"(\S+) \([^)]+\)\s+(\S+) \([^)]+\)\s+(-?\d+\.\d+)", line)
        require(path and path[2] not in paths, "duplicate or unrecognized endpoint")
        paths[path[2]] = (float(path[3]), path[1])
    values = [s for s, _ in paths.values()]
    negatives = [s for s in values if s < 0]
    require(math.isfinite(worst) and math.isfinite(tns) and worst == min(values)
            and abs(math.fsum(negatives) - tns) <= max(0.000001, 0.0000005*len(negatives)),
            "per-endpoint slacks disagree with OpenSTA")
    end = min(paths, key=lambda k: paths[k][0])
    return paths, dict(worst_ns=worst, tns_ns=tns, violations=len(negatives),
                       start=paths[end][1], end=end)


def parse(text, bp):
    require(text.startswith("@@POINT ") and text.endswith("@@DONE\n")
            and not re.search(r"^(Warning|Error):", text, re.M), "incomplete or noisy timing run")
    parts = text[:-len("@@DONE\n")].split("@@POINT ")[1:]
    seq = sta.sequence(bp)
    require(len(parts) == len(seq), "wrong number of timing trials")
    baseline, rows = {}, []
    for index, (part, ps) in enumerate(zip(parts, seq)):
        head, *blocks = part.split("@@EDGE ")
        require(head == f"{index} {bp} {ps}\n" and len(blocks) == 2, "wrong timing override")
        row = dict(uncertainty_ps=ps)
        for (edge, delay), block in zip(sta.EDGES.items(), blocks):
            label, body = block.split("\n", 1)
            require(label == edge, "wrong analysis type")
            paths, row[edge] = endpoints(body, delay)
            if index == 0:
                baseline[edge] = paths
            else:
                old = baseline[edge]
                require(paths.keys() == old.keys(), "missing or changed timing endpoints")
                # OpenSTA accumulates rounded clock and data arrival times.
                # Allow 20 fs on a delta (1/50 of the smallest 1 ps step).
                # Baseline restoration below still requires exact equality.
                require(all(abs(paths[k][0]-old[k][0]+(ps-250)/1000) < 0.000020 for k in paths),
                        "an uncertainty override was ineffective")
                if index == len(seq)-1:
                    require(paths == old, "return to signoff uncertainty changed the timing")
        rows.append(row)
    require(rows[0] == rows[-1], "failed return to baseline")
    return rows[:-1], {e: set(paths) for e, paths in baseline.items()}


def validate(report, route):
    require(report["source"] == digest(Path(sta.__file__)) and report["checker"] == digest(Path(__file__))
            and report["inputs"] == dict(NETLIST=route["route"]["hashes"]["nl"],
                                         SPEF=route["windows"]["spef_sha256"],
                                         SDC=route["windows"]["constraints_sha256"])
            and report["libraries"] == route["loads"]["libraries"], "unrelated STA run")
    expected = [f"{c}_{bp}" for c in pw.CORNERS for bp in sta.DERATES]
    require(set(report["runs"]) == set(expected) and report["independent_rebuild"] is False
            and report["scope"] == "extracted digital block, nominal RC", "incomplete stress grid")
    require(report["endpoint_count"] == 3333 and report["endpoint_sha256"] ==
            "9fefb4a869af581591bd9a09035e85e80a41eb7d2b4bcf11609e49462e561ac0",
            "lost endpoint coverage")
    for corner in pw.CORNERS:
        original = route["route"]["corners"]["nom_"+corner]
        for bp in sta.DERATES:
            item = report["runs"][f"{corner}_{bp}"]
            rows = item["rows"]
            require(item["script"] == sha(sta.script(corner, bp)) and re.fullmatch(r"[a-f0-9]{64}", item["log"])
                    and [r["uncertainty_ps"] for r in rows] == list(sta.sequence(bp)[:-1])
                    and item["return_to_baseline"] is True, "wrong timing trials")
            for edge in sta.EDGES:
                start = rows[0][edge]["worst_ns"]
                if bp == 500:
                    require(abs(start-original[edge+"_ns"]) < 0.000001, "signoff mismatch")
                previous = 0
                for row in rows:
                    point = row[edge]
                    ws, tns, n = (point[k] for k in ("worst_ns", "tns_ns", "violations"))
                    require(all(math.isfinite(v) for v in (ws, tns)) and point["start"] and point["end"]
                            and type(n) is int and previous <= n <= 3333 and (n > 0) == (ws < 0)
                            and (tns == 0 if n == 0 else ws*n-0.0001 <= tns <= ws+0.000001)
                            and abs(ws-start+(row["uncertainty_ps"]-250)/1000) < 0.000006,
                            "unphysical or inconsistent slack")
                    previous = n


def check_checkpoint(report, route):
    """Preserve both the positive baseline and the measured failure boundaries."""
    validate(report, route)
    for corner, edge, bp, counts in (
        ("fast", "hold", 500, {250: 0, 286: 0, 287: 1, 300: 4, 310: 22, 350: 190}),
        ("slow", "setup", 500, {250: 0, 555: 0, 556: 1, 600: 5}),
        ("fast", "hold", 600, {250: 0, 300: 10}),
        ("slow", "setup", 600, {250: 0, 300: 0}),
        ("slow", "setup", 750, {250: 16}), ("fast", "hold", 1000, {250: 8})):
        for ps, expected in counts.items():
            require(point(report, corner, ps, bp)[edge]["violations"] == expected,
                    "changed stress boundary or lost negative control")


def collect(directory, route):
    data = read(directory/"inputs.json")
    data.update(checker=digest(Path(__file__)), independent_rebuild=False,
                scope="extracted digital block, nominal RC")
    reference = None
    for corner in pw.CORNERS:
        for bp in sta.DERATES:
            key = f"{corner}_{bp}"
            item = data["runs"][key]
            log, src = directory/(key+".log"), directory/(key+".tcl")
            require(digest(log) == item["log"] and digest(src) == item["script"], "stale timing file")
            rows, names = parse(log.read_text(), bp)
            if reference is None:
                reference = names["hold"]
            require(names["hold"] == names["setup"] == reference, "inconsistent endpoint set")
            item.update(rows=rows, return_to_baseline=True)
    data.update(endpoint_count=len(reference), endpoint_sha256=sha("\n".join(sorted(reference))+"\n"))
    validate(data, route)
    return data


def point(report, corner, ps, bp=500):
    key, = [k for k in report["runs"] if k.startswith(corner+"_") and k.endswith("_"+str(bp))]
    row, = [r for r in report["runs"][key]["rows"] if r["uncertainty_ps"] == ps]
    return row


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("raw", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--route", type=Path, default=ROOT/"evidence/oe-route.json")
    args = ap.parse_args()
    result = collect(args.raw, read(args.route))
    args.output.write_text(json.dumps(result, indent=2)+"\n")
    for ps in sta.GRID[:-1]:
        print(ps, point(result, "fast", ps)["hold"], point(result, "slow", ps)["setup"])
