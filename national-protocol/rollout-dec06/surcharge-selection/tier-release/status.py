"""Rebuild the national inventory from immutable audit CSVs and publication receipts."""
import argparse
import csv
import sys
from pathlib import Path

from campaign import history,read
from protocol import HERE,P,decide,digest,metrics,schedule


def inventory(runs):
    legacy = HERE.parent/"paired-paper-freeze-20261201/results"
    released = read(legacy/"manifest.json") if (legacy/"manifest.json").is_file() else {}
    for config in sorted((HERE/"states").glob("*.json"),key=lambda p:(read(p)["district_count"],p.stem)):
        state = config.stem
        for tier in P["tiers"]:
            root = runs/P["version"]/state/tier
            checks = history(root)
            status, passed, end = "input gate pending", "", ""
            gate_file = HERE/"pilot-inputs"/state/"vote_gate.json"
            if gate_file.exists() and read(gate_file)["flags"]:
                status = "vote gate failed"
            review = gate_file.with_name("county_review.json")
            if review.is_file() and read(review)["protocol"]==P["version"]:
                status = "county review required" if read(review)["flags"] else "geography gate pending"
            if checks:
                ident = read(root/"identity.json")
                if ident["config_sha256"] != digest(config) or ident["protocol_sha256"] != digest(HERE/"protocol.json"):
                    raise ValueError(f"Stale audit identity at {root}")
                status,passed,_ = decide(checks)
                end = checks[-1][0]
                if status=="frozen":
                    leaf=root/"audits"/f"{end:08d}"
                    manifest=read(leaf/"manifest.json")
                    if (manifest["diagnostics_sha256"]!=digest(leaf/"diagnostics.csv")
                        or manifest["config_sha256"]!=digest(config)
                        or manifest["protocol_sha256"]!=digest(HERE/"protocol.json")
                        or manifest["release_sha256"]!=digest(HERE/"release.json")):
                        raise ValueError("Freeze manifest differs from diagnostic evidence")
            elif (root/"gate.json").is_file():
                status = "awaiting first audit"
            old = ""
            if released and state in ("TX","NC") and tier=="baseline":
                path = state.lower()+"/results.json"
                if digest(legacy/path) != released["output_sha256"][path]: raise ValueError("Changed paper release")
                old = read(legacy/path)["reference_tag"]+" (paired paper freeze)"
            if state=="TX":
                folder = HERE.parent/"refined-ensemble-20261125"
                tables = sorted(folder.glob("diagnostics_[0-9]*.csv"),key=lambda p:p.stat().st_mtime)
                waves = []
                for t in tables:
                    if not t.stem.split("_",1)[1].isdigit(): continue
                    with t.open() as f: rows=[r for r in csv.DictReader(f) if r["specification"]==tier]
                    if rows: waves.append((int(t.stem.split("_")[1]),sum(r["pass"]=="True" for r in rows),len(rows)))
                if waves:
                    w,n,total = max(waves)
                    old += f" refined {n}/{total} at {w}" + (" (stalled)" if tier=="counties" else "")
            if state=="PA" and tier=="baseline" and (HERE.parent/"pennsylvania-pilot-20261201/campaign/diagnostics").is_dir():
                folder = HERE.parent/"pennsylvania-pilot-20261201/campaign/diagnostics"
                table = max(folder.glob("[0-9]*.csv"))
                with table.open() as f: rows=list(csv.DictReader(f))
                old = f"transfer pilot {sum(r['passed']=='True' for r in rows)}/{len(rows)} at {int(table.stem)}"
                campaign = folder.parent
                if (campaign/"december-cutoff-report.json").exists():
                    old += " ("+read(campaign/"december-cutoff-report.json")["reason"]+")"
                elif (campaign/"december-resume-launch.json").exists():
                    old += " (resumed from 26000; Dec 14 cutoff)"
            yield [state,read(config)["district_count"],tier,P["version"],status,end,passed,len(metrics()),old.strip()]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs",type=Path)
    writer=csv.writer(sys.stdout)
    writer.writerow(["state","districts","tier","protocol","status","steps","passing_statistics","statistics","legacy_evidence"])
    writer.writerows(inventory(parser.parse_args().runs))
