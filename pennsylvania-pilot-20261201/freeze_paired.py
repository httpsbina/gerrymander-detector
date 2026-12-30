"""Export Pennsylvania paired draws, diagnostics and ranks at a verified passing wave."""
import argparse
import json
import pickle
from pathlib import Path
from tempfile import TemporaryDirectory

import geopandas as gpd
import numpy as np
import pandas as pd

from audit_wave import (DATA, FIELDS, HERE, JOBS, WARMUP, diagnostics, electoral_metrics,
                        rank_summary, sha)
from build import plt


def paired_draws(end, score_dir):
    weights = gpd.read_file(DATA, layer="precincts", ignore_geometry=True, columns=FIELDS)[FIELDS].to_numpy(dtype=int)
    grouped = []
    for cohort, seed, _ in JOBS:
        rows, counts = [], []
        for start in range(0, end, 1000):
            segment = f"segment-{start:08d}-{start+1000:08d}"
            folder = HERE / "campaign" / cohort / str(seed) / segment
            cache = json.loads((score_dir / cohort / str(seed) / (segment + ".json")).read_text())
            receipt = json.loads((folder / "receipt.json").read_text())
            if cache["segment_receipt_sha256"] != sha(folder / "receipt.json"):
                raise ValueError(f"Segment or scores changed at {folder}")
            for step in range(max(600,start+100), start+1001, 100):
                key, = [k for k in receipt["files"] if k.endswith(f"_next{step}.pkl")]
                if sha(folder / key) != receipt["files"][key]:
                    raise ValueError(f"Changed checkpoint at {folder / key}")
                with (folder / key).open("rb") as stream:
                    saved = pickle.load(stream)
                draw = cache["draws"][str(step)]
                if saved["plan_hash"] != draw["plan_hash"]:
                    raise ValueError("Mismatched electoral and geographic assignment")
                labels = np.array([saved["assignment"][i] for i in range(len(weights))], dtype=int)
                counts.append(np.stack([np.bincount(labels, weights=col)[1:] for col in weights.T], axis=1).astype(int))
                rows.append(dict(cohort=cohort, seed=seed, step=step-1, plan_hash=draw["plan_hash"], **draw["geography"]))
        table = pd.DataFrame(rows)
        if table.step.tolist() != list(range(599, end, 100)):
            raise ValueError("Incomplete paired assignment series")
        for metric, values in electoral_metrics(np.stack(counts)).items():
            table[metric] = values
        grouped.append(table)
    return pd.concat(grouped, ignore_index=True)


def figure(draws, metrics, enacted, output):
    fig, axes = plt.subplots(1, len(metrics), figsize=(3 * len(metrics), 3.1), squeeze=False)
    for ax, metric in zip(axes[0], metrics):
        values = draws[metric]
        bins = np.arange(values.min()-.5, values.max()+1.5) if pd.api.types.is_integer_dtype(values) else "auto"
        ax.hist(values, bins=bins, color="#557784")
        ax.axvline(enacted[metric], color="#a74732", lw=2)
        ax.set_title(metric.replace("largest continuous", "Largest").replace("mean_distance_km", "Mean distance (km)")
                     .replace("normalized_rms_radius", "Normalized radius").replace("mean_polsby_popper", "Mean Polsby–Popper"),
                     fontsize=9, wrap=True)
        ax.spines[["top","right"]].set_visible(False)
    axes[0,0].set_ylabel("Saved plans")
    fig.text(.02,.96,"Pennsylvania reference plans and enacted Carter plan (vertical line)",fontsize=12)
    fig.tight_layout(rect=(0,0,1,.9))
    fig.savefig(output, dpi=170)
    plt.close(fig)


def export(end, target):
    import hashlib
    folder = HERE / "campaign/diagnostics"
    source = folder / f"{end:08d}.json"
    result = json.loads(source.read_text())
    if len(result["rows"]) != 48 or not all(row["passed"] for row in result["rows"]):
        raise ValueError("All 48 native and paired metric checks must pass before export")
    replay = folder / f"replay-{end:08d}.json"
    receipt = json.loads(replay.read_text())
    if not receipt["empty_geographic_cache_at_start"] or not sha(source) == receipt["official_audit_sha256"] == receipt["recomputed_audit_sha256"]:
        raise ValueError("Independent replay receipt does not match")
    pins = {key: result[key] for key in ("dataset_sha256","runner_sha256")}
    cache_key = hashlib.sha256(json.dumps({**result["measurement_sources"], **pins}, sort_keys=True).encode()).hexdigest()
    draws = paired_draws(end, HERE / "campaign/scored" / cache_key)
    estimates = result["carter_scores"]
    metrics = [k for k in draws if k in estimates]
    if len(metrics) != 12:
        raise ValueError("Incomplete paired electoral or geographic measures")
    reports = []
    for row in result["rows"]:
        name, cohort = row["metric"], row["cohort"]
        if name not in metrics:
            continue
        selection = draws if cohort == "pooled" else draws[draws.cohort == cohort]
        matrix = np.stack([group[name].to_numpy() for _, group in selection.groupby("seed", sort=True)])
        current = diagnostics(matrix)
        for stat in ("rank_split_rhat", "bulk_ess", "tail_ess"):
            np.testing.assert_allclose(current[stat], row[stat], rtol=1e-12, atol=1e-12)
        for section, data in (("full", matrix), ("first half", matrix[:, :matrix.shape[1]//2]),
                              ("second half", matrix[:, matrix.shape[1]//2:])):
            rank = rank_summary(data, estimates[name])
            if section == "full" and rank != row["carter_rank"]:
                # Different chain row order may introduce only floating-point roundoff.
                for k, value in rank.items():
                    if isinstance(value, float):
                        np.testing.assert_allclose(value, row["carter_rank"][k], atol=1e-12, rtol=1e-12)
                    elif value != row["carter_rank"][k]:
                        raise ValueError(f"Changed rank for {cohort}/{name}")
            reports.append(dict(cohort=cohort, metric=name, window=section, draws=data.size, **rank))
    if target.exists():
        raise FileExistsError(target)
    with TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "export"
        stage.mkdir()
        draws.to_csv(stage / "paired_draws.csv", index=False)
        pd.DataFrame(reports).to_csv(stage / "carter_ranks.csv", index=False)
        for contest in ("President", "US Senate"):
            figure(draws, [k for k in metrics if k.startswith(contest)], estimates, stage / (contest.replace(" ","_") + ".png"))
        figure(draws, [k for k in metrics if not k.startswith(("President","US Senate"))], estimates, stage / "geography.png")
        manifest = {"state":"PA", "election_year":2024, "reference":"Carter and dispersed starts",
                    "states_per_chain":end, "warmup":WARMUP, "chains":len(JOBS), "paired_draws":len(draws),
                    "full_audit_sha256":sha(source),"independent_replay_sha256":sha(replay),
                    "precinct_sensitivity_sha256":sha(HERE / "enacted_precinct_bounds.json"), **pins,
                    "exporter_sha256":sha(Path(__file__)), "output_sha256":{p.name:sha(p) for p in sorted(stage.iterdir())}}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        stage.rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("end", type=int)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export(args.end, args.output)
