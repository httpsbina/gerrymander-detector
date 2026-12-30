"""Replay the registered Texas 400,000-step assignments with 2024 votes."""

import argparse
import hashlib
import json
from pathlib import Path
import pickle
import sys
from types import SimpleNamespace

import arviz as az
from gerrychain import Graph
import geopandas as gpd
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1] / "httpsbina/gerrymander-detector"
sys.path.insert(0, str(ROOT))
from paper.score_checkpoint_elections import load_votes, sha, vote_seats
from src.analysis.audit_ensemble_chains import load_chain
from src.chain.checkpoint_integrity import provenance, validate_checkpoint

CAMPAIGN = Path("outputs/analysis/geographic_continuation_20261118")
FREEZE = Path("deliverables/texas-geographic-freeze-400000/freeze_manifest.json")
FREEZE_SHA = "8537e789b015583c402569988ed231d9d53e18115b4951ef49d6eb90f265a0ef"
COHORTS = {"tx_rebuild": "Baseline", "tx_dispersed": "Dispersed"}
STEPS = np.arange(599, 400_000, 100)


def record(path, checksums, expected=None):
    path = Path(path)
    digest = sha(ROOT / path)
    if expected is not None and expected != digest:
        raise ValueError(f"Input checksum mismatch: {path}")
    checksums[str(path)] = digest
    return ROOT / path


def tally_votes(assignment, weights, districts):
    totals = np.stack([np.bincount(assignment, weights=column, minlength=districts + 1)[1:]
                       for column in weights.T], axis=1).reshape(districts, -1, 2)
    if (totals.sum(axis=2) <= 0).any():
        raise ValueError("Empty district vote totals")
    return (totals[:, :, 0] > totals[:, :, 1]).sum(axis=0)


def audit_stats(samples):
    if np.ptp(samples) == 0:
        return {"status": "constant", "rhat": None, "bulk_ess": None,
                "tail_ess": None, "mcse": None}
    with np.errstate(invalid="ignore", divide="ignore"):
        stats = {"rhat": float(az.rhat(samples, method="rank")),
                 "bulk_ess": float(az.ess(samples, method="bulk")),
                 "tail_ess": float(az.ess(samples, method="tail")),
                 "mcse": float(az.mcse(samples, method="mean"))}
    return {"status": "evaluated", **{k: v if np.isfinite(v) else None for k, v in stats.items()}}


def summarize(chains, office, enacted):
    samples = np.stack(chains)
    below, tied, above = (int(mask.sum()) for mask in
                         (samples < enacted, samples == enacted, samples > enacted))
    return {"office": office, "enacted": enacted, "median": float(np.median(samples)),
            "below": below, "tied": tied, "above": above, "draws": samples.size,
            "at_or_below": (below + tied) / samples.size,
            "seat_diagnostics": audit_stats(samples),
            "rank_indicator_diagnostics": audit_stats((samples <= enacted).astype(int)),
            "by_chain": [{"below": int((chain < enacted).sum()),
                          "tied": int((chain == enacted).sum()),
                          "at_or_below_first_half": int((chain[:len(chain) // 2] <= enacted).sum()),
                          "at_or_below_second_half": int((chain[len(chain) // 2:] <= enacted).sum())}
                         for chain in samples]}


def replay_group(group, spec, checkpoints, checksums, freeze_checksums):
    if (spec["steps"], spec["warmup"], spec["districts"]) != (400_000, 500, 38):
        raise ValueError("Unexpected Texas replay scope")
    dataset = record(spec["dataset"], checksums, spec["dataset_sha256"])
    votes, models, enacted, inventory = load_votes(ROOT, "tx", dataset, checksums)
    frame = gpd.read_file(dataset, layer="precincts")
    graph = Graph.from_geodataframe(frame)
    pairs = sorted(tuple(sorted((str(a), str(b)))) for a, b in graph.edges)
    left, right = np.array(pairs, dtype=int).T
    edge_strings = np.array([f"{a}:{b}" for a, b in pairs], dtype=object)
    weights = votes.reshape(len(votes), -1)

    transition, = spec["platform_transitions"]
    receipt_path = record(transition["path"], checksums, transition["sha256"])
    receipt = json.loads(receipt_path.read_text())
    for name, expected in receipt["files"].items():
        record(name, checksums, expected)
    lineage = {chain["seed"]: chain for chain in receipt["chains"]}
    source = CAMPAIGN / "source_histories" / group / "checkpoints"
    target = CAMPAIGN / "verification" / group / "native_boundary/checkpoints"
    tag = f"{spec['epsilon']:g}".replace(".", "p")
    coordinates = set(range(len(votes)))
    rows = []
    for seed in spec["seeds"]:
        print(f"Replaying {COHORTS[group]} seed {seed}", flush=True)
        chain = lineage[seed]
        expected = spec["expected_checkpoint_provenance"][str(seed)]
        switch = chain["first_new_segment_step"]
        graph_identity = provenance(SimpleNamespace(dataset=dataset, **expected["configuration"]),
                                    graph, ROOT / "src/chain/run_ensemble.py")["graph_sha256"]
        if (graph_identity != expected["graph_sha256"] or chain["target_provenance"] != expected
                or switch != chain["last_source_step"] + 1 or not chain["assignment_and_rng_preserved"]):
            raise ValueError(f"Unexpected graph or transition for {seed}")
        prefix = f"{spec['prefix']}_checkpoint_eps{tag}_seed{seed}_next"
        terminal = (Path(spec["input_dir"]).parent / "checkpoints" /
                    f"{prefix}{spec['steps']}.pkl")
        pinned = record(terminal, checksums, freeze_checksums[str(terminal)])
        end = target / terminal.name
        if pinned.resolve() != (ROOT / end).resolve():
            raise ValueError(f"Terminal checkpoint path differs: {seed}")
        trace = checkpoints[(checkpoints.group == group) & (checkpoints.seed == seed)]
        if not np.array_equal(trace.step.to_numpy(), STEPS):
            raise ValueError(f"Frozen checkpoint coverage differs: {seed}")
        trace_dir = ROOT / spec["input_dir"]
        pattern = f"{spec['prefix']}_chain_eps{tag}_seed{seed}_steps*.csv"
        for segment in sorted(trace_dir.glob(pattern)):
            relative_path = str(segment.relative_to(ROOT))
            record(relative_path, checksums, freeze_checksums[relative_path])
        history = load_chain(SimpleNamespace(**{**spec, "input_dir": trace_dir}), seed)
        if len(history) != spec["steps"] or not np.array_equal(
                history.iloc[STEPS].plan_hash.to_numpy(), trace.plan_hash.to_numpy()):
            raise ValueError(f"Frozen trace does not match the checkpoint inventory: {seed}")
        expected_seats = history.dem_seats.to_numpy()
        for item in trace.itertuples(index=False):
            boundary = item.step + 1
            old = boundary < switch
            path = record((source if old else target) / f"{prefix}{boundary}.pkl", checksums)
            with path.open("rb") as stream:
                saved = pickle.load(stream)
            validate_checkpoint(saved, chain["source_provenance"] if old else expected, seed)
            assignment = saved["assignment"]
            if saved["next_step"] != boundary or assignment.keys() != coordinates:
                raise ValueError(f"Checkpoint identity mismatch: {path}")
            labels = np.fromiter((assignment[node] for node in range(len(votes))),
                                 dtype=int, count=len(votes))
            if set(np.unique(labels)) != set(range(1, spec["districts"] + 1)):
                raise ValueError(f"District assignment differs: {path}")
            cut_digest = hashlib.sha256("|".join(edge_strings[labels[left] != labels[right]])
                                        .encode()).hexdigest()
            if cut_digest != item.plan_hash or cut_digest != saved["plan_hash"]:
                raise ValueError(f"Cut-edge fingerprint mismatch: {path}")
            counts = tally_votes(labels, weights, spec["districts"])
            if counts[0] != expected_seats[item.step]:
                raise ValueError(f"Presidential score mismatch: {path}")
            if boundary in (600, switch, switch + 100, spec["steps"]):
                np.testing.assert_array_equal(counts, vote_seats(votes, labels, spec["districts"]))
            rows.append({"cohort": COHORTS[group], "seed": seed, "step": item.step,
                         "plan_hash": cut_digest, **{m["office"]: n for m, n in zip(models, counts)}})
    return rows, {"models": models, "enacted": enacted["2025"], "inputs": inventory}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    checksums = {}
    freeze = json.loads(record(FREEZE, checksums, FREEZE_SHA).read_text())
    expected = freeze["checksums"]
    manifest = freeze["manifest"]
    manifest = json.loads(record(manifest, checksums, expected[manifest]).read_text())
    for name, digest in manifest["source_code"].items():
        record(name, checksums, digest)
    record("paper/score_checkpoint_elections.py", checksums)
    record("src/analysis/audit_ensemble_chains.py", checksums)
    csv = freeze["geographic"]["complete_scores"]
    checkpoints = pd.read_csv(record(csv, checksums, expected[csv]), usecols=[
        "group", "seed", "step", "plan_hash"])
    checkpoints = checkpoints[checkpoints.step >= 500].astype({"seed": int, "step": int})
    if set(manifest["experiments"]) != set(COHORTS) or len(checkpoints) != 31_960:
        raise ValueError("Unexpected cohort or checkpoint inventory")
    rows, reference = [], None
    for group, spec in manifest["experiments"].items():
        scores, metadata = replay_group(group, spec, checkpoints, checksums, expected)
        if reference is not None and metadata != reference:
            raise ValueError("Election definitions differ by cohort")
        rows.extend(scores)
        reference = metadata
    scores = pd.DataFrame(rows)
    if len(scores) != len(checkpoints):
        raise ValueError("Replay coverage differs")
    stats = {}
    for label, group in [("Pooled", scores), *scores.groupby("cohort")]:
        seeds = group.seed.unique().tolist()
        stats[label] = {"seeds": seeds, "results": [
            summarize([group.loc[group.seed == seed, model["office"]].to_numpy() for seed in seeds],
                      model["office"], enacted)
            for model, enacted in zip(reference["models"], reference["enacted"])]}
    report = {"enacted_map": "PLANC2333", "states_per_chain": 400_000, "warmup": 500,
              "checkpoint_interval": 100, "election": reference, "statistics": stats,
              "input_sha256": checksums, "scorer_sha256": sha(__file__),
              "runtime_python": sys.version,
              "versions": {"arviz": az.__version__, "numpy": np.__version__,
                           "pandas": pd.__version__, "geopandas": gpd.__version__}}
    args.output.mkdir()
    scores.to_csv(args.output / "checkpoint_scores.csv", index=False)
    (args.output / "results.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
