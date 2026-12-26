"""Fetch only the eight reviewed upstream files. Never write the shared tool tree."""
from hashlib import sha256
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / "build/sigrok"
UPSTREAM = "71f451443029322d57376214c330b518efd84f88"
URL = f"https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/{UPSTREAM}/decoders/"


def hashes():
    def entries(path):
        return {p:h for h,p in (s.split() for s in path.read_text().splitlines()
                                if s and not s.startswith("#"))}
    common = entries(ROOT/"evals/field/decoders.sha256")
    return {**{p:h for p,h in common.items() if p.startswith("common/srdhelper/")},
            **entries(HERE/"decoders.sha256")}


def fetch(extra=None):
    for path,digest in {**hashes(), **(extra or {})}.items():
        dest = CACHE / "decoders" / path
        if dest.is_file() and sha256(dest.read_bytes()).hexdigest()==digest:
            continue
        raw = subprocess.check_output(["curl","--fail","--silent","--show-error","--retry","3",
                                       "--max-time","25",URL+path])
        if sha256(raw).hexdigest()!=digest:
            raise ValueError("upstream decoder mismatch: "+path)
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(raw)
        print("verified",path)


if __name__=="__main__":
    fetch()
