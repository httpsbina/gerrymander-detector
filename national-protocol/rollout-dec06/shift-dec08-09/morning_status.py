"""Build the 44-state morning table from intake status and committed cohort audits."""
import csv
import hashlib
import json
from pathlib import Path

shift = Path(__file__).resolve().parent
national = shift.parents[1]
runs = national / "pilot-runs"

def tier_status(row):
    state, tier, version = (row[k] for k in ("state", "tier", "protocol"))
    root = runs / version / state / tier
    audits = sorted((root / "audits").glob("*/decision.json"))
    if audits:
        path = audits[-1]
        decision = json.loads(path.read_bytes())
        sha = hashlib.sha256((path.parent / "diagnostics.csv").read_bytes()).hexdigest()
        assert sha == decision["diagnostics_sha256"]
        assert decision["state"] == state and decision["tier"] == tier
        return f"{decision['status']} at {decision['steps']:,} ({decision['pass_count']}/12; {version})"
    if "infeasible" in row["status"]:
        return "infeasible"
    heads = [max(c.glob("[0-9]*/receipt.json"), default=None) for c in root.glob("chain-*") if c.is_dir()]
    steps = [int(p.parent.name) for p in heads if p]
    if steps:
        return f"sampling, {len(steps)}/8 chains with receipts; first audit pending"
    return "no committed draws"

with (national / "pilot-report.lock").open("a") as lock:
    import fcntl
    fcntl.flock(lock, fcntl.LOCK_SH)
    with (national / "status.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
table = {}
for row in rows:
    state = row["state"]
    item = table.setdefault(state, {"state":state})
    if row["tier"] == "baseline":
        for k in ("electoral_gate", "geography_gate", "enrollment"):
            item[k] = row[k]
    item[row["tier"]] = tier_status(row)
assert len(table)==44
path = shift / "morning-state-status.csv"
temp = path.with_suffix(".tmp")
with temp.open("w", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=["state","electoral_gate","geography_gate","enrollment","baseline","compactness","counties"])
    writer.writeheader()
    writer.writerows(table[state] for state in sorted(table))
temp.replace(path)
