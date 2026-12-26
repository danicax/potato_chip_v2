"""Fetch a single predetermined quicknet round. No reroll or latest-round fallback."""
import json
from urllib.request import urlopen
from .draw import CHAIN, HERE, ROUND, draw


def get(relay,path):
    url = "https://"+relay+"/v2/beacons/quicknet/"+path
    with urlopen(url,timeout=20) as response:
        return json.load(response)


def fetch():
    records = []
    for relay in ("api.drand.sh","api3.drand.sh"):
        info = get(relay,"info")
        if info["chain_hash"]!=CHAIN or info["genesis_time"]+info["period"]*(ROUND-1)!=1798297404:
            raise ValueError("wrong beacon or schedule")
        r = get(relay,"rounds/"+str(ROUND))
        draw(r)
        records.append(dict(round=r["round"],signature=r["signature"]))
    if records[0]!=records[1]:
        raise ValueError("public relays disagree")
    path = HERE/"beacon.json"
    if path.exists() and json.loads(path.read_text())!=records[0]:
        raise ValueError("refuse to replace a conflicting round")
    path.write_text(json.dumps(records[0],indent=2)+"\n")
    print(json.dumps(draw(records[0]),indent=2))


if __name__=="__main__":
    fetch()
