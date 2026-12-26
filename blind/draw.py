"""Reproduce the preregistered draw from the public quicknet signature."""
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROUND = 35164680
CHAIN = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"


def draw(beacon):
    if beacon.get("round") != ROUND:
        raise ValueError("wrong quicknet round")
    signature = bytes.fromhex(beacon["signature"])
    if len(signature) != 48:
        raise ValueError("bad quicknet signature length")
    seed = sha256(signature).digest()
    pool = (HERE/"pool.txt").read_text().splitlines()
    if len(pool)!=34 or sorted(set(pool))!=pool:
        raise ValueError("unexpected protocol pool")
    def rank(name):
        return sha256(seed+name.encode("ascii")).digest()
    picked = sorted(pool,key=rank)[:6]
    return {"round":ROUND,"chain_hash":CHAIN,"randomness":seed.hex(),
            "tasks":[{"decoder":name,"payload":sha256(b"payload/"+rank(name)).hexdigest()[:16]}
                     for name in picked]}


if __name__ == "__main__":
    print(json.dumps(draw(json.loads((HERE/"beacon.json").read_text())),indent=2))
