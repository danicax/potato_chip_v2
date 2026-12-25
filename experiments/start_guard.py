"""Program an existing wait delay to disambiguate START after a displaced SCL edge."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from arch.firmware import sensor as firmware
from . import sensor as s
from v2.report import need


def image(case, delay=5, qualify=True):
    code = list(s.program(case.profile))
    need(len(code) == 2 and code[1] == firmware.MONITOR, "sensor monitor changed")
    if delay:
        code[1] = s.p.once(code[1], "wait sda 0", f"wait sda 0 @{delay}")
    img = s.n.image(case.pins, code)
    need(img[:3] == bytes((32, 0, 1)) and img[5] < 64, "unsupported image")
    return img[:5] + bytes([img[5] | (128 if qualify else 0)]) + img[6:]


def run():
    counts, failures, examples, manifest = Counter(), Counter(), [], []
    exe = s.build()
    baseline = s.n.build()
    for case in s.corpus():
        peer = s.encode(case)
        img = image(case)
        direct = image(case, 0, False)
        need(len(img) == len(direct), "grew firmware")
        clean = next(s.n.replay(baseline, direct, [peer], 1))
        for seed, label in (("", "original"), ("unseen/", "holdout")):
            sites = list(s.trials(clean[0], seed + case.name))
            inputs = [peer] + [s.inject(peer, pin, pos, width) for pin, pos, width, _ in sites]
            controls = [("-", 0, 0, "clean")] + sites
            captures = list(s.n.replay(exe, img, inputs, 1))
            need(len(captures) == len(controls) == 97, "incomplete replay")
            for (pin, pos, width, where), cap in zip(controls, captures):
                reason, margin = s.judge(case, cap)
                key = f"{label}/{where}/{width}"
                counts[key] += 1
                if reason:
                    failures[key] += 1
                    if failures[key] <= 2:
                        examples.append(dict(test=key, case=case.name, pin=pin, clock=pos, rule=reason))
                if width == 0:
                    need(reason is None and margin >= 25, "clean deadline regression")
            manifest.append(dict(case=case.name, sample=label, image_sha256=sha256(img).hexdigest(),
                                 sites_sha256=sha256(json.dumps(sites).encode()).hexdigest()))
        print(case.name, flush=True)
    need(len(manifest) == 40 and len(counts) == 18, "missing profiles")
    return dict(hz=s.contract.HZ, rtl_sha256=s.p.digest(exe.parent/"project.sv"), delay=5,
                sources={str(file.relative_to(s.p.ROOT)):s.p.digest(file) for file in
                         (Path(__file__), Path(s.__file__), Path(firmware.__file__))},
                manifest=manifest, counts={k:dict(total=v, failed=failures[k]) for k,v in sorted(counts.items())},
                examples=examples)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--output", type=Path, default=s.WORK/"start-guard.json")
    args = parser.parse_args()
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(result["counts"])
