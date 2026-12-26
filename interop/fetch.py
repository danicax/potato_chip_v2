"""Fetch the additional SHA-256 pinned sigrok modules into build/sigrok only."""
from pathlib import Path
from blind.fetch_decoders import fetch

HERE = Path(__file__).resolve().parent
FILES = {path:digest for digest,path in
         (line.split() for line in (HERE/"decoders.sha256").read_text().splitlines())}

if __name__=="__main__":
    fetch(FILES)
