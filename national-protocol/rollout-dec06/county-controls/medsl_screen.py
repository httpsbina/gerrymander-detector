"""Screen a supplied MEDSL release. This script never promotes controls into a run."""
import argparse
import csv
import json
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
R = HERE.parent

def candidate_total(rows):
    """Aggregate party lines separately so fusion votes survive the mode roll-up."""
    lines = defaultdict(list)
    for row in rows:
        lines[row["party"].strip().upper()].append(row)
    votes = 0
    methods = set()
    for line in lines.values():
        totals = [row for row in line if row["mode"].strip().upper() == "TOTAL"]
        selected = totals or line
        modes = [row["mode"].strip().upper() for row in selected]
        values = [int(row["candidatevotes"]) for row in selected]
        if len(set(modes)) != len(modes) or ("" in modes and len(modes) > 1) or min(values) < 0:
            raise ValueError("ambiguous mode or negative count in selected candidate rows")
        votes += sum(values)
        methods.add("TOTAL" if totals else "single unlabeled row" if modes == [""] else "sum modes")
    return votes, " + ".join(sorted(methods))

def screen(path, state, year):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        delimiter = "\t" if "\t" in stream.readline() else ","
        stream.seek(0)
        groups = defaultdict(list)
        for row in csv.DictReader(stream,delimiter=delimiter):
            if row["state_po"]!=state or row["year"]!=str(year) or "PRESIDENT" not in row["office"].upper():continue
            name = row["candidate"].upper()
            matches=[party for party,surname in [("D","BIDEN" if year==2020 else "HARRIS"),("R","TRUMP")] if re.search(r"\b"+surname+r"\b",name)]
            if not matches:continue
            party,=matches
            fips=row["county_fips"].strip()
            if not re.fullmatch(r'\d{1,5}(?:\.0)?',fips):raise ValueError(f"Unassigned county row: {row['county_name']}")
            groups[int(Decimal(fips)),party].append(row)
    with ZipFile(R/state/f"{state.lower()}2020.pl.zip") as archive,archive.open(f"{state.lower()}geo2020.pl") as f:
        counties={int(parts[9]) for line in f if (parts:=line.decode("latin1").split("|"))[2]=="050"}
    expected={(county,party) for county in counties for party in ("D","R")}
    if groups.keys()!=expected:raise ValueError(f"county coverage: missing {sorted(expected-groups.keys())}, extra {sorted(groups.keys()-expected)}")
    totals = {key:candidate_total(rows) for key,rows in groups.items()}
    fec=json.loads((R/state/"fec.json").read_text())["certified_votes"]
    policy=json.loads((R/"surcharge-selection/reference-release/protocol.json").read_text())
    limits=next(value for value in policy.values() if isinstance(value,dict) and "state_fraction" in value)
    comparisons={}
    for party in ("D","R"):
        value=sum(count for (county,p),(count,method) in totals.items() if p==party)
        target=fec[f"pres{year}_{party}"]
        comparisons[party]=dict(count=value,fec=target,delta=value-target,within_materiality=abs(value-target)<=Decimal(str(limits["state_fraction"]))*target)
    return dict(state=state,year=year,comparisons=comparisons,counties=[dict(county=f"{county:05d}",party=party,votes=count,method=method) for (county,party),(count,method) in sorted(totals.items())])

if __name__=="__main__":
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("dataset",type=Path); args.add_argument("state"); args.add_argument("year",type=int,choices=(2020,2024))
    ns=args.parse_args()
    print(json.dumps(screen(ns.dataset,ns.state,ns.year),indent=2))
