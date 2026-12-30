"""Cross-check both Idaho state canvass exports against the official county result tables."""
import csv
import hashlib
import html
import json
import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = HERE.parent / "ID"

def plain(value):
    return " ".join(html.unescape(re.sub("<[^>]*>", " ", value)).split())

def number(value):
    return int(value.replace(",", ""))

def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in (value.values() if isinstance(value, dict) else value):
            yield from strings(item)

def tables2020():
    page = (HERE/"idaho-2020.html").read_text()
    table, = [t for t in re.findall(r"<table\b.*?</table>", page, re.S|re.I)
              if "Counties Joseph R. Biden" in plain(t) and "Donald J. Trump" in plain(t)]
    rows = [[plain(c) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.S|re.I)]
            for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table, re.S|re.I)]
    header, = [row for row in rows if "Joseph R. Biden" in row]
    return {r[0]: (number(r[header.index("Joseph R. Biden")]), number(r[header.index("Donald J. Trump")]))
            for r in rows if len(r)==len(header) and re.fullmatch(r"[\d,]+",r[1])}

def tables2024():
    page = (HERE/"idaho-2024.html").read_text()
    assert "Results are official" in page
    result = {}
    for data in re.findall('<script type="application/json"[^>]*>(.*?)</script>',page,re.S):
        for string in strings(json.loads(data)):
            if "(DEM)" not in string or "(REP)" not in string:continue
            text=plain(string)
            match=re.match(r"^([a-zA-Z ]+) County ",text)
            if match:
                counts=tuple(number(re.search(pattern,text)[1]) for pattern in
                             [r"Kamala D\. Harris \(DEM\) ([\d,]+)",r"Donald J\. Trump \(REP\) ([\d,]+)"])
                result[match[1]]=counts
    return result

for year,official in [(2020,tables2020()),(2024,tables2024())]:
    with (STATE/f"county-control-{year}.csv").open() as f:
        rows=csv.DictReader(f)
        expected={r["County"]:tuple(number(r[key]) for key in (
            next(k for k in r if ("Biden" if year==2020 else "Harris") in k),
            next(k for k in r if "Trump" in k))) for r in rows if r["County"]!="Totals"}
    assert len(expected)==44 and all(official.get(k)==v for k,v in expected.items()), year
print("All 176 Idaho county-candidate-year counts independently matched the official result tables.")
out=HERE/"bundles/ID";out.mkdir(parents=True,exist_ok=True)
src=HERE.parent/"rdh-website/ID/report-bundle"
for p in src.iterdir():
    if p.name!="controls.json" and not (out/p.name).exists():(out/p.name).symlink_to(os.path.relpath(p,out))
ctl=json.loads((src/"controls.json").read_text())
for name,path in {"county_returns.csv":STATE/"overnight-candidate-county-controls.csv",
                  "official-2020.html":HERE/"idaho-2020.html","official-2024.html":HERE/"idaho-2024.html"}.items():
    if not (out/name).exists():(out/name).symlink_to(os.path.relpath(path,out))
    ctl["files"][name]=hashlib.sha256(path.read_bytes()).hexdigest()
ctl["sources"]["county_returns"]={"file":"county_returns.csv","url":"https://voteidaho.gov/election-results/","evidence":["official-2020.html","official-2024.html"]}
(out/"controls.json").write_text(json.dumps(ctl,indent=2)+"\n")
