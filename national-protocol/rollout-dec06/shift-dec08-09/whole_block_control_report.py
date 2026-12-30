"""Join pinned county controls and whole-block geography for isolated report-mode gates."""
import csv
import gzip
import json
import os
import sys
from pathlib import Path

shift = Path(__file__).resolve().parent
rollout = shift.parent
release = rollout / "surcharge-selection/reference-release"
sys.path.insert(0, str(release))
from protocol import digest
from gate_checks import inspect

def screen(state):
    geo = rollout / "whole-block-bundles" / state
    votes = rollout / "county-controls/bundles" / state
    out = shift / "combined-reports" / state
    out.mkdir(exist_ok=True, parents=True)
    controls = json.loads((geo / "controls.json").read_text())
    for folder in [geo, votes]:
        manifest = json.loads((folder / "controls.json").read_text())
        controls["sources"].update(manifest["sources"])
        for name, expected in manifest["files"].items():
            source = folder / name
            assert digest(source) == expected
            if name == "block_votes.csv.gz":
                continue
            target = out / name
            if not target.exists():
                target.symlink_to(os.path.relpath(source, out))
            assert digest(target) == expected
            controls["files"][name] = expected
    with gzip.open(geo / "block_units.csv.gz", "rt") as stream:
        mapping = {}
        for row in csv.DictReader(stream):
            key = row["block"]
            assert key not in mapping and row["unit_id"]
            mapping[key] = row["unit_id"]
    target = out / "block_votes.csv.gz"
    with gzip.open(votes / target.name, "rt") as stream, gzip.open(target, "wt") as writer:
        reader = csv.DictReader(stream)
        sink = csv.DictWriter(writer, fieldnames=reader.fieldnames)
        sink.writeheader()
        for row in reader:
            row["unit_id"] = mapping.pop(row["block"])
            sink.writerow(row)
    assert not mapping
    controls["files"][target.name] = digest(target)
    (out / "controls.json").write_text(json.dumps(controls, indent=2) + "\n")
    cfg = json.loads((release / "states" / (state + ".json")).read_text())
    results = inspect(cfg, out)
    (out / "report.json").write_text(json.dumps(results, indent=2) + "\n")
    print(state, {k:v for k,v in results.items() if v["status"]!="pass"}, flush=True)

if __name__ == "__main__":
    for state in sys.argv[1:]:
        screen(state)
