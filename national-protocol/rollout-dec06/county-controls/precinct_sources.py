"""Retrieve RDH's public precinct methodology linked by each 2024 block README."""
import csv
import hashlib
import html
import json
import re
import sys
import time
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlsplit

HERE=Path(__file__).resolve().parent
R=HERE.parent
def fetch(url,path):
    if urlsplit(url).hostname!="redistrictingdatahub.org":raise ValueError("Unexpected metadata host")
    if path.exists():return path.read_text(errors="replace")
    with urlopen(url,timeout=12) as response:
        data=response.read()
    path.write_bytes(data)
    path.with_suffix(path.suffix+".receipt.json").write_text(json.dumps(dict(url=url,retrieved=datetime.now(timezone.utc).isoformat(),sha256=hashlib.sha256(data).hexdigest()),indent=2))
    return data.decode(errors="replace")

states=["TX","PA"]+[r["state"] for r in csv.DictReader((R/"rdh-website/gate-summary.csv").open()) if r["state"]!="CA"]
for state in (sys.argv[1:] or states):
    dest=HERE/"lineage"/state;dest.mkdir(parents=True,exist_ok=True)
    try:
        readme=next((R/state).glob("readme_*_2024_gen_2020_blocks*.txt")).read_text(errors="replace")
        url=next(u for u in re.findall(r'https://redistrictingdatahub.org/dataset/[^\]\)\s]+',readme) if "precinct" in u)
        try:
            page=fetch(url,dest/"catalog.html")
        except Exception:
            catalog=(R/state/"rdh-catalog.html").read_text()
            urls=sorted(set(re.findall(r'href="(https://redistrictingdatahub.org/dataset/[^"]*2024-general-election-precinct[^"]*boundaries/)"',catalog)))
            if len(urls)!=1:raise
            page=fetch(urls[0],dest/"catalog.html")
        meta=next(html.unescape(u) for u in re.findall(r'href=["\x27]([^"\x27]+)["\x27]',page) if "readme" in u.lower() and ".txt" in u.lower())
        fetch(meta,dest/"precinct-readme.txt")
        print(state,"ok",flush=True)
    except Exception as err:
        print(state,type(err).__name__,str(err),flush=True)
    time.sleep(0.2)
