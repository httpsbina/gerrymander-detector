"""Replay the North Carolina 45,000-step checkpoints for the 2024 comparisons."""

import argparse
import json
from pathlib import Path
import pickle
import re
import sys
from types import SimpleNamespace

import arviz as az
import geopandas as gpd
from gerrychain import Graph
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1] / "httpsbina/gerrymander-detector"
sys.path.insert(0, str(ROOT))
from paper.score_checkpoint_elections import load_votes, sha, vote_seats
from paper.validate_checkpoint_elections import assignment_hash
from src.chain.checkpoint_integrity import provenance, validate_checkpoint

CAMPAIGN = Path("outputs/analysis/geographic_continuation_20261118")
MANIFEST = CAMPAIGN / "production/nc_045000/primary/snapshot/manifest.json"
OFFICES = ("President", "Governor")


def record(path, checksums):
    checksums[str(path.relative_to(ROOT))] = sha(path)
    return checksums[str(path.relative_to(ROOT))]


def checkpoints(group, spec, checksums, edges):
    transition, = spec["platform_transitions"]
    receipt_path = ROOT / transition["path"]
    if record(receipt_path, checksums) != transition["sha256"]:
        raise ValueError("Transition receipt checksum mismatch")
    receipt = json.loads(receipt_path.read_text())
    for name, expected in receipt["files"].items():
        if record(ROOT / name, checksums) != expected:
            raise ValueError(f"Transition input checksum mismatch: {name}")
    chains = {item["seed"]: item for item in receipt["chains"]}
    source = ROOT / CAMPAIGN / "source_histories" / group / "checkpoints"
    target = ROOT / CAMPAIGN / "verification" / group / "native_boundary/checkpoints"
    tag = f"{spec['epsilon']:g}".replace(".", "p")
    for seed in spec["seeds"]:
        prefix = f"{spec['prefix']}_checkpoint_eps{tag}_seed{seed}_next"
        pattern = f"{spec['prefix']}_chain_eps{tag}_seed{seed}_steps*.csv"
        traces = []
        for path in sorted((ROOT / spec["input_dir"]).glob(pattern)):
            if not re.search(r"steps\d+-\d+\.csv$", path.name):
                raise ValueError(f"Invalid trace path: {path}")
            record(path, checksums)
            traces.append(pd.read_csv(path, usecols=["step", "plan_hash", "dem_seats"]))
        trace = pd.concat(traces).set_index("step", verify_integrity=True).sort_index()
        if trace.index.tolist() != list(range(spec["steps"])):
            raise ValueError("Trace is incomplete")
        chain = chains[seed]
        switch = chain["first_new_segment_step"]
        if (switch != chain["last_source_step"] + 1
                or not chain["assignment_and_rng_preserved"]
                or chain["target_provenance"] != spec["expected_checkpoint_provenance"][str(seed)]):
            raise ValueError("Unexpected transition lineage")
        for boundary in range(100, spec["steps"] + 1, 100):
            step = boundary - 1
            if step < spec["warmup"]:
                continue
            name = f"{prefix}{boundary}.pkl"
            path = (source if boundary < switch else target) / name
            record(path, checksums)
            with path.open("rb") as stream:
                saved = pickle.load(stream)
            expected = chain["source_provenance" if boundary < switch else "target_provenance"]
            validate_checkpoint(saved, expected, seed)
            assignment = saved["assignment"]
            row = trace.loc[step]
            if (saved["next_step"] != boundary or set(assignment) != set(range(len(assignment)))
                    or saved["plan_hash"] != row.plan_hash
                    or assignment_hash(assignment, edges) != row.plan_hash):
                raise ValueError(f"Assignment identity mismatch: {path}")
            yield seed, step, row, [assignment[node] for node in range(len(assignment))]


def diagnostics(samples):
    if np.ptp(samples) == 0:
        return {"status": "constant", "rhat": None, "bulk_ess": None, "tail_ess": None,
                "mcse": None}
    statistics = {
        "rhat": float(az.rhat(samples, method="rank")),
        "bulk_ess": float(az.ess(samples, method="bulk")),
        "tail_ess": float(az.ess(samples, method="tail")),
        "mcse": float(az.mcse(samples, method="mean")),
    }
    return {"status": "evaluated", **{name: value if np.isfinite(value) else None
                                     for name, value in statistics.items()}}


def summary(frame, enacted):
    results = []
    for cohort, subset in [("Pooled", frame), *frame.groupby("start")]:
        for office in OFFICES:
            samples = subset.pivot(index="seed", columns="step", values=office).to_numpy()
            if not np.isfinite(samples).all():
                raise ValueError("Missing score for one or more chains")
            seats = enacted[office]
            below = int((samples < seats).sum())
            tied = int((samples == seats).sum())
            results.append({
                "cohort": cohort, "office": office, "enacted_dem_seats": seats,
                "median": float(np.median(samples)), "mean": float(np.mean(samples)),
                "below": below, "tied": tied, "above": int((samples > seats).sum()),
                "draws": samples.size, "at_or_below_fraction": (below + tied) / samples.size,
                "seat_diagnostics": diagnostics(samples),
                "rank_indicator_diagnostics": diagnostics((samples <= seats).astype(int)),
            })
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    checksums = {}
    record(ROOT / MANIFEST, checksums)
    manifest = json.loads((ROOT / MANIFEST).read_text())
    for name, expected in manifest["source_code"].items():
        if record(ROOT / name, checksums) != expected:
            raise ValueError(f"Manifest source checksum mismatch: {name}")
    records = []
    enacted = {}
    for group, spec in manifest["experiments"].items():
        dataset = ROOT / spec["dataset"]
        if record(dataset, checksums) != spec["dataset_sha256"]:
            raise ValueError(f"Dataset changed: {dataset}")
        frame = gpd.read_file(dataset, layer="precincts")
        graph = Graph.from_geodataframe(frame)
        expected = spec["expected_checkpoint_provenance"][str(spec["seeds"][0])]
        actual = provenance(SimpleNamespace(dataset=dataset, **expected["configuration"]),
                            graph, ROOT / "src/chain/run_ensemble.py")
        if actual["graph_sha256"] != expected["graph_sha256"]:
            raise ValueError(f"Unexpected graph identity: {group}")
        votes, models, scores, inventory = load_votes(ROOT, "nc", dataset, checksums)
        indexes = {model["office"]: i for i, model in enumerate(models)}
        current_enacted = {office: scores["2025"][indexes[office]] for office in OFFICES}
        if enacted and current_enacted != enacted:
            raise ValueError("Enacted scores differ across cohorts")
        enacted = current_enacted
        selected = votes[:, [indexes[office] for office in OFFICES], :]
        edges = list(graph.edges)
        for seed, step, row, assignment in checkpoints(group, spec, checksums, edges):
            counts = vote_seats(selected, assignment, spec["districts"])
            if counts[0] != row.dem_seats:
                raise ValueError(f"Presidential seat replay mismatch: {group}/{seed}/{step}")
            records.append({"start": spec["starting_plan"], "seed": seed, "step": step,
                            "plan_hash": row.plan_hash, **dict(zip(OFFICES, counts))})
    frame = pd.DataFrame(records)
    if len(frame) != 2670 or not (frame.groupby("seed").size() == 445).all():
        raise ValueError("Unexpected checkpoint count")
    report = {"enacted_map": "2025 C2025E", "states_per_chain": 45000, "warmup": 500,
              "checkpoint_interval": 100, "election_input": inventory,
              "results": summary(frame, enacted), "inputs_sha256": checksums,
              "scorer_sha256": sha(__file__), "runtime_python": sys.version,
              "versions": {"arviz": az.__version__, "numpy": np.__version__,
                           "pandas": pd.__version__, "geopandas": gpd.__version__}}
    args.output.mkdir()
    frame.to_csv(args.output / "checkpoint_scores.csv", index=False)
    (args.output / "results.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
