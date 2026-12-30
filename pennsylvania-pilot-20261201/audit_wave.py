"""Verify committed PA chains and report native and paired electoral diagnostics."""
import argparse
import hashlib
import sqlite3
from tempfile import NamedTemporaryFile
import os
import json
import pickle
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from preflight import CANDIDATES, HERE, sha
from run_pilot import DATA, JOBS, RUNNER

PROJECT = HERE.parent
DETECTOR = PROJECT / "httpsbina/gerrymander-detector"
sys.path.insert(0, str(DETECTOR))
sys.path.insert(0, str(PROJECT / "redraw-comparison-20261124"))
from measure_geography import Measurement
from ensemble import continuous_scan
from historical import proportional_tips, rational_tips
from src.analysis.audit_rebuild_campaign import diagnostics
sys.path.insert(0, str(PROJECT / "paired-paper-freeze-20261201"))
from build import rank_summary

PRIMARY = ("dem_seats", "cut_edges", "efficiency_gap", "mean_median")
WARMUP = 500
FIELDS = [control[3] for control in CANDIDATES.values()]


def electoral_metrics(counts):
    """Score both statewide contests on precisely the same archived assignments."""
    result = {}
    for offset, contest in ((0, "President"), (2, "US Senate")):
        dem, rep = counts[:, :, offset], counts[:, :, offset + 1]
        a, b = dem[0].sum(), rep[0].sum()
        if np.any(dem + rep == 0):
            raise ValueError("No two-party votes in a district")
        tips = proportional_tips(dem, rep, a, b)
        margin = (dem - rep) * max(a, b) + abs(b - a) * (rep if b >= a else -dem)
        result[f"{contest} observed seats"] = (dem > rep).sum(axis=1)
        result[f"{contest} parity seats"] = (margin > 0).sum(axis=1)
        result[f"{contest} majority threshold (%)"] = 100 * np.sort(tips, axis=1)[:, dem.shape[1] // 2]
        result[f"{contest} largest continuous 1.5-point gain"] = continuous_scan(
            tips, 1.5, lambda row: rational_tips(dem[row], rep[row], a, b)
        )[0]
    return result


def save_new(path, content):
    path.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.link(temp, path)
        finally:
            temp.unlink()


def read_chain(root, seed, end, units, pins, geography, sorted_edges, score_dir):
    previous = None
    traces, counts, locations = [], [], []
    for start in range(0, end, 1000):
        folder = root / str(seed) / f"segment-{start:08d}-{start+1000:08d}"
        receipt = json.loads((folder / "receipt.json").read_text())
        if previous != receipt["parent"]:
            raise ValueError(f"Parent mismatch at {folder}")
        for name, digest in receipt["files"].items():
            if sha(folder / name) != digest:
                raise ValueError(f"Changed file {folder / name}")
        trace_name, = [name for name in receipt["files"] if name.endswith(".csv")]
        frame = pd.read_csv(folder / trace_name).set_index("step")
        if list(frame.index) != list(range(start, start + 1000)) or not frame.seed.eq(seed).all():
            raise ValueError(f"Invalid trace sequence at {folder}")
        traces.append(frame)
        segment_scores = score_dir / root.name / str(seed) / (folder.name + ".json")
        source = sha(folder / "receipt.json")
        archived = {}
        if segment_scores.exists():
            saved = json.loads(segment_scores.read_text())
            if saved["segment_receipt_sha256"] != source:
                raise ValueError(f"Scored segment changed at {folder}")
            archived = saved["draws"]
        measured = {}
        for step in range(start + 100, start + 1001, 100):
            name, = [key for key in receipt["files"] if key.endswith(f"_next{step}.pkl")]
            with (folder / name).open("rb") as stream:
                cp = pickle.load(stream)
            if (cp["seed"] != seed or cp["next_step"] != step or
                    cp["plan_hash"] != frame.at[step-1, "plan_hash"] or
                    any(cp["provenance"][k] != v for k, v in pins.items())):
                raise ValueError(f"Checkpoint differs from trace or pinned inputs at {folder / name}")
            if step == start + 1000 and name != receipt["terminal"]:
                raise ValueError(f"Incorrect terminal checkpoint at {folder}")
            if step <= WARMUP:
                continue
            labels = np.array([cp["assignment"][i] for i in range(len(units))], dtype=int)
            if len(cp["assignment"]) != len(units) or set(labels) != set(range(1, 18)):
                raise ValueError("Invalid PA partition")
            cut = labels[sorted_edges[0]] != labels[sorted_edges[1]]
            payload = "|".join(sorted_edges[2][cut])
            if hashlib.sha256(payload.encode()).hexdigest() != cp["plan_hash"]:
                raise ValueError("Assignment does not reproduce the saved cut-edge fingerprint")
            district = np.stack([np.bincount(labels, weights=col)[1:] for col in units.T], axis=1).astype("int64")
            if not np.array_equal(district.sum(axis=0), units.sum(axis=0)):
                raise ValueError("District votes fail conservation")
            if (district[:, 0] > district[:, 1]).sum() != frame.at[step-1, "dem_seats"]:
                raise ValueError("Replayed presidential seats differ from native trace")
            counts.append(district)
            if archived:
                draw = archived[str(step)]
                if draw["plan_hash"] != cp["plan_hash"]:
                    raise ValueError(f"Scored partition changed at {folder}")
            else:
                draw = {"plan_hash": cp["plan_hash"], "geography": geography.score(labels)}
            measured[str(step)] = draw
            locations.append(draw["geography"])
        if not archived:
            save_new(segment_scores, json.dumps({"segment_receipt_sha256": source, "draws": measured},
                                                sort_keys=True, allow_nan=False) + "\n")
        previous = receipt["files"][receipt["terminal"]]
    trace = pd.concat(traces).iloc[WARMUP:]
    return {**{k: trace[k].to_numpy() for k in PRIMARY}, **electoral_metrics(np.stack(counts)),
            **{key: np.array([draw[key] for draw in locations]) for key in locations[0]}}


def audit(end):
    if end < 5000 or end % 5000:
        raise ValueError("Select a complete 5,000-state pilot boundary")
    pins = {"runner_sha256": sha(RUNNER), "dataset_sha256": sha(DATA)}
    if pins["dataset_sha256"] != json.loads((HERE / "run-inputs/starts.json").read_text())["sha256"]:
        raise ValueError("Starting dataset fingerprint differs")
    units = gpd.read_file(DATA, layer="precincts", columns=["UNIQUE_ID", *FIELDS], ignore_geometry=True)
    votes = units[FIELDS].to_numpy(dtype="int64")
    indexes = dict(zip(units.UNIQUE_ID, units.index))
    with sqlite3.connect(f"file:{DATA}?mode=ro", uri=True) as conn:
        pairs = sorted(tuple(sorted((str(indexes[a]), str(indexes[b])))) for a, b in
                       conn.execute("SELECT unit_a,unit_b FROM validated_rook_edges"))
    sorted_edges = (np.array([int(a) for a,b in pairs]), np.array([int(b) for a,b in pairs]),
                    np.array([f"{a}:{b}" for a,b in pairs]))
    if list(votes.sum(axis=0)) != [control[4] for control in CANDIDATES.values()]:
        raise ValueError("Candidate totals differ from certified totals")
    cohorts = {"enacted": [], "dispersed": []}
    geography = Measurement()
    carter = geography.verify_carter()
    carter_counts = np.stack([np.bincount(geography.carter, weights=column)[1:]
                             for column in votes.T], axis=1).astype("int64")
    carter_scores = {key: value.item() for key, value in electoral_metrics(carter_counts[None]).items()}
    carter_scores.update(carter)
    measurement_sources = [Path(__file__), PROJECT / "paired-paper-freeze-20261201/build.py",
                           PROJECT / "redraw-comparison-20261124/ensemble.py",
                           PROJECT / "redraw-comparison-20261124/historical.py",
                           DETECTOR / "src/analysis/audit_rebuild_campaign.py", HERE / "measure_geography.py", HERE / "score_enacted.py",
                           *(PROJECT / "httpsbina/gerrymander-paper-cleanup/paper" / (name + ".py")
                             for name in ("geographic_clustering", "geographic_refinement", "parallel_analysis"))]
    sources = {str(path.relative_to(PROJECT)): sha(path) for path in measurement_sources}
    cache_key = hashlib.sha256(json.dumps({**sources, **pins}, sort_keys=True).encode()).hexdigest()
    score_dir = HERE / "campaign/scored" / cache_key
    for cohort, seed, _ in JOBS:
        cohorts[cohort].append(read_chain(HERE / "campaign" / cohort, seed, end, votes, pins, geography, sorted_edges, score_dir))
    cohorts["pooled"] = cohorts["enacted"] + cohorts["dispersed"]
    rows = []
    for cohort, chains in cohorts.items():
        for metric in chains[0]:
            matrix = np.stack([chain[metric] for chain in chains])
            stats = diagnostics(matrix)
            if metric in carter_scores:
                stats["carter_rank"] = rank_summary(matrix, carter_scores[metric])
            rows.append(dict(state="PA", cohort=cohort, metric=metric, draws_per_chain=matrix.shape[1],
                             passed=stats["all_finite"] and not stats["screening_flags"], **stats))
    return {"states_per_chain": end, "discarded_initial_states": WARMUP, **pins,
            "measurement_sources": sources, "carter_scores": carter_scores, "registered_freeze": False, "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("end", type=int)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = audit(args.end)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
