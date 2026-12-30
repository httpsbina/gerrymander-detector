"""Audit complete refined-graph waves with the project's numerical screens."""

import hashlib
import json
from pathlib import Path
import pickle
import sys

import geopandas as gpd
import numpy as np
import pandas as pd

from prepare import HERE, PROJECT, ROOT, sha

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PROJECT / "redraw-comparison-20261124"))
from ensemble import continuous_scan
from historical import proportional_tips, rational_tips
from src.analysis.audit_rebuild_campaign import diagnostics

ELECTIONS = {"President": ("G24PREDHAR","G24PRERTRU"), "US Senate": ("G24USSDALL","G24USSRCRU")}
PRIMARY = ("dem_seats", "efficiency_gap", "cut_edges", "mean_median")
WARMUP = 500


def check_chain(chain, end, weights):
    parts, outcomes = [], []
    start = 0
    parent = None
    for segment in sorted(chain.glob("segment-*")):
        receipt = json.loads((segment / "segment.json").read_text())
        if receipt["start"] != start or receipt["parent_checkpoint_sha256"] != parent:
            raise ValueError(f"Gap in saved chain: {segment}")
        if receipt["end"] > end:
            raise ValueError(f"Wave ends inside {segment}")
        t = segment / receipt["trace"]
        if sha(t) != receipt["trace_sha256"]:
            raise ValueError(f"Trace checksum differs: {t}")
        table = pd.read_csv(t)
        if table.step.tolist() != list(range(start, receipt["end"])):
            raise ValueError("Trace does not cover its committed segment")
        parts.append(table)
        start = receipt["end"]
        parent = receipt["terminal_sha256"]
        for name, digest in receipt["checkpoint_sha256"].items():
            path = segment / name
            if sha(path) != digest:
                raise ValueError(f"Checkpoint checksum differs: {path}")
            with path.open("rb") as stream:
                cp = pickle.load(stream)
            step = cp["next_step"] - 1
            if step < WARMUP:
                continue
            if cp["plan_hash"] != table.plan_hash.iloc[step - receipt["start"]]:
                raise ValueError("Checkpoint plan differs from trace")
            labels = np.fromiter((int(cp["assignment"][i]) for i in range(len(weights))), dtype=int)
            if len(cp["assignment"]) != len(weights) or set(labels) != set(range(1,39)):
                raise ValueError("Unexpected checkpoint district partition")
            counts = np.stack([np.bincount(labels, weights=column)[1:]
                               for column in weights.T], axis=1).astype(np.int64)
            if not np.array_equal(counts.sum(axis=0), weights.sum(axis=0)):
                raise ValueError("Election totals differ in district replay")
            outcomes.append((step, counts))
    if start != end:
        raise ValueError(f"Incomplete wave chain: {chain}")
    rows = pd.concat(parts,ignore_index=True)
    ordered = sorted(outcomes)
    if [r[0] for r in ordered] != list(range(599, end, 100)):
        raise ValueError("Incomplete saved assignment series")
    counts = np.stack([r[1] for r in ordered])
    results = {k: rows[k].to_numpy()[WARMUP:] for k in PRIMARY}
    for i, contest in enumerate(ELECTIONS):
        d, r = counts[:, :, i*2], counts[:, :, i*2+1]
        a, b = d[0].sum(), r[0].sum()
        tips = proportional_tips(d, r, a, b)
        results[f"{contest}: parity"] = ((d-r)*max(a,b) + abs(b-a)*(r if b>=a else -d) > 0).sum(axis=1)
        results[f"{contest}: majority threshold"] = 100*np.sort(tips, axis=1)[:,19]
        exact = lambda idx: rational_tips(d[idx],r[idx],a,b)
        results[f"{contest}: largest continuous 1.5-point gain"] = continuous_scan(tips,1.5,exact)[0]
    return rows, results


def review_matrix(samples):
    half = samples.shape[1] // 2
    halves = [samples[:, :half], samples[:, half:]]
    a, b = (float(v.mean()) for v in halves)
    return {**diagnostics(samples), "first_half_mean": a, "second_half_mean": b,
            "second_minus_first": b-a,
            "chain_means": samples.mean(axis=1).tolist(),
            "chain_minima": samples.min(axis=1).tolist(), "chain_maxima": samples.max(axis=1).tolist()}


def wave_audit(campaign, policy, end):
    from run import COHORTS, pinned
    pinned_data = pinned()
    data = gpd.read_file(pinned_data["candidate_path"], layer="precincts", ignore_geometry=True)
    columns = [c for values in ELECTIONS.values() for c in values]
    votes = data[columns].to_numpy(dtype=np.int64)
    groups, traces = {}, {}
    for cohort, (_, seeds) in COHORTS.items():
        parsed = [check_chain(campaign / policy / cohort / str(seed),end,votes) for seed in seeds]
        traces[cohort] = [row[0] for row in parsed]
        groups[cohort] = {k: np.stack([measure[k] for _,measure in parsed]) for k in parsed[0][1]}
    groups["Pooled"] = {k: np.concatenate([groups[c][k] for c in COHORTS]) for k in groups["previous"]}
    entries = {cohort: {name: review_matrix(values) for name,values in measures.items()}
               for cohort,measures in groups.items()}
    passed = all(entry["all_finite"] and not entry["screening_flags"]
                 for metrics in entries.values() for entry in metrics.values())
    sensitivity = {}
    if passed:
        for warmup in (0,250,500,1000):
            selected = {**traces, "Pooled": [t for subgroup in traces.values() for t in subgroup]}
            sensitivity[str(warmup)] = {name: {k: diagnostics(np.stack([t[k].to_numpy()[warmup:] for t in group]))
                                               for k in PRIMARY} for name,group in selected.items()}
    folder = campaign / "diagnostics" / policy
    folder.mkdir(parents=True,exist_ok=True)
    output = folder / f"{end:08d}.json"
    record = {"policy": policy,"state_count_per_chain": end,"warmup": WARMUP,
              "primary_samples": "Every retained chain state","election_samples": "Every original saved 100-state assignment",
              "numerical_screen_pass": passed,"registered_freeze": False,"cohort_metrics": entries,
              "primary_warmup_sensitivity_on_pass": sensitivity,
              "input_kernel_sha256": pinned_data["runner_sha256"]}
    with output.open("x") as f:
        json.dump(record,f,indent=2,allow_nan=False)
        f.write("\n")
    print(f"{policy} {end} all numerical screens pass={passed}",flush=True)
