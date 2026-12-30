"""Reproduce geographic freeze evidence from a matched continuation snapshot."""

import argparse
from itertools import combinations
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
from PIL import Image

from paper.geographic_continue import GEOGRAPHIC, Geography, passes
from paper.geographic_clustering import sha
from paper.review_precision import half_comparison, independent_difference
from src.analysis.audit_rebuild_campaign import METRICS, load_chain


def read_json(path):
    return json.loads(path.read_text())


def require_archive_coverage(scores, definitions, state, steps, spacing):
    if list(scores.state.unique()) != [state]:
        raise ValueError("Archived geography has an unexpected state")
    expected = {(cohort, seed) for cohort, spec in definitions.items() for seed in spec["seeds"]}
    if set(scores[["group", "seed"]].itertuples(index=False, name=None)) != expected:
        raise ValueError("Archived geography has an unexpected cohort or seed")
    step_index = np.arange(spacing - 1, steps, spacing)
    for _, chain in scores.groupby(["group", "seed"]):
        if not np.array_equal(np.sort(chain.step.to_numpy()), step_index):
            raise ValueError("Archived geography has missing or duplicated steps")
    return step_index


def require_geographic_screens(report, cohorts, warmup):
    groups = {"joint": sum(cohorts.values()), **cohorts}
    if (set(report["cohorts"]) != groups.keys()
            or not report["geographic_screens_pass"] or not report["all_diagnostics_finite"]):
        raise ValueError("Geographic screening did not pass")
    warmups = report["warmup_sensitivity"]
    expected = {f"{group}:{burn}" for group in groups for burn in (0, 250, warmup, 1000)}
    if warmups.keys() != expected:
        raise ValueError("Incomplete geographic warmup sensitivity")
    for group, count in groups.items():
        if not passes(warmups[f"{group}:{warmup}"], count):
            raise ValueError(f"Geographic screen failed for {group} at warmup {warmup}")


def verify_figures(source, replay):
    for name in ("geographic_diagnostics.json", "window_stability.csv"):
        if (source / name).read_bytes() != (replay / name).read_bytes():
            raise ValueError(f"Geographic replay differs for {name}")
    with Image.open(source / "geographic_traces.png") as expected, Image.open(
        replay / "geographic_traces.png"
    ) as actual:
        if expected.size != actual.size or expected.convert("RGBA").tobytes() != actual.convert("RGBA").tobytes():
            raise ValueError("Geographic trace replay pixels differ")


def precision_review(arrays, diagnostics, metrics, mcse_value):
    summaries = {}
    for cohort, entries in arrays.items():
        by_metric = {}
        for metric in metrics:
            samples = entries[metric]
            mcse = mcse_value(diagnostics[cohort][metric])
            halves = half_comparison(samples)
            if (not math.isfinite(mcse) or any(halves[key]["status"] != "finite"
                    for key in ("first_mcse_mean", "second_mcse_mean"))):
                raise ValueError(f"Nonfinite precision or half-history diagnostic for {cohort}/{metric}")
            by_metric[metric] = {"mean": float(samples.mean()), "mcse_mean": mcse,
                                 "half_history": halves}
        summaries[cohort] = by_metric
    comparisons = []
    for left, right in combinations(summaries, 2):
        values = {}
        for metric in metrics:
            a, b = summaries[left][metric], summaries[right][metric]
            result = independent_difference(a["mean"], b["mean"], a["mcse_mean"], b["mcse_mean"])
            if not math.isfinite(result["combined_mcse"]):
                raise ValueError(f"Nonfinite combined MCSE for {left}/{right}/{metric}")
            values[metric] = result
        comparisons.append({"cohorts_in_difference_order": [left, right], "metrics": values})
    return {"cohorts": summaries, "comparisons_second_minus_first": comparisons}


def verify(root, paper, cache, milestone, wave_manifest, output, scorer_class=Geography):
    geography = milestone / "geography"
    primary_file = milestone / "primary/audit/diagnostics.json"
    snapshot_file = milestone / "primary/snapshot/manifest.json"
    definitions = read_json(snapshot_file)["experiments"]
    wave = read_json(wave_manifest)["experiments"]
    primary = read_json(primary_file)
    geographic = read_json(geography / "geographic_diagnostics.json")
    if primary["manifest_sha256"] != sha(snapshot_file):
        raise ValueError("Primary audit does not match the snapshot")
    lengths = {(e["steps"], e["warmup"], e["state"]) for e in definitions.values()}
    if len(lengths) != 1 or len(definitions) < 2:
        raise ValueError("Expected equal-length cohorts for one state")
    steps, warmup, _ = lengths.pop()
    spacing = 100  # Checkpoint cadence fixed by the geographic campaign.
    if warmup != 500 or steps <= 1000 or steps % spacing:
        raise ValueError("Snapshot does not have the campaign's warmup and checkpoint cadence")
    identity_fields = ("state", "dataset", "assignment_col", "steps", "warmup", "seeds", "prefix",
                       "expected_checkpoint_provenance")
    for cohort, definition in definitions.items():
        if any(wave[cohort].get(key) != definition.get(key) for key in identity_fields):
            raise ValueError(f"Wave and snapshot differ for {cohort}")
    scores = pd.read_csv(geography / "geographic_scores.csv", float_precision="round_trip")
    state = geographic["state"]
    step_index = require_archive_coverage(scores, definitions, state, steps, spacing)
    counts = {cohort: len(e["seeds"]) for cohort, e in definitions.items()}
    require_geographic_screens(geographic, counts, warmup)

    primary_arrays, geographic_arrays, terminal_rows = {}, {}, []
    for cohort, definition in definitions.items():
        traces, measured = [], []
        spec = SimpleNamespace(**{**definition, "input_dir": root / definition["input_dir"]})
        for seed in definition["seeds"]:
            trace = load_chain(spec, seed)
            rows = scores[(scores.group == cohort) & (scores.seed == seed)].sort_values("step")
            if not np.array_equal(trace.iloc[step_index].plan_hash.to_numpy(), rows.plan_hash.to_numpy()):
                raise ValueError(f"Geographic plan hash differs for {cohort}/{seed}")
            traces.append(trace.iloc[warmup:])
            measured.append(rows[rows.step >= warmup])
            terminal_rows.append(rows.index[-1])
        primary_arrays[cohort] = {
            metric: np.stack([trace[metric].to_numpy(float) for trace in traces]) for metric in METRICS}
        geographic_arrays[cohort] = {
            metric: np.stack([trace[metric].to_numpy(float) for trace in measured]) for metric in GEOGRAPHIC}

    scorer = scorer_class(root, paper, cache)
    scorer.table = scores.drop(index=terminal_rows)
    for cohort in definitions:
        scorer.update(cohort, wave[cohort])
    keys = ["state", "group", "seed", "step", "plan_hash"]
    actual = scorer.table[scorer.table.step == steps - 1].sort_values(keys)
    expected = scores.loc[terminal_rows].sort_values(keys)
    if not np.array_equal(actual[keys].to_numpy(), expected[keys].to_numpy()):
        raise ValueError("Terminal geographic checkpoint identities differ")
    np.testing.assert_allclose(actual[list(GEOGRAPHIC)], expected[list(GEOGRAPHIC)], rtol=1e-10, atol=1e-10)

    scorer.table = scores
    scorer.update = lambda *_: None
    regenerated = scorer.audit(state, definitions, output)
    require_geographic_screens(regenerated, counts, warmup)
    verify_figures(geography, output)
    record = {
        "state": state, "steps_per_chain": steps, "warmup": warmup, "checkpoint_spacing": spacing,
        "checkpoint_scores_linked_to_trace": len(scores),
        "terminal_measurements_recomputed": len(terminal_rows) * len(GEOGRAPHIC),
        "geographic_diagnostics_and_windows_byte_identical": True,
        "geographic_trace_pixels_identical": True,
        "primary_precision": precision_review(primary_arrays, {
            cohort: primary["experiments"][cohort]["diagnostics"] for cohort in definitions
        }, METRICS, lambda row: row["mcse_mean"]),
        "geographic_precision": precision_review(geographic_arrays, {
            cohort: geographic["cohorts"][cohort]["metrics"] for cohort in definitions
        }, GEOGRAPHIC, lambda row: row["mcse_mean"]["value"]),
        "input_sha256": {str(path.relative_to(root)): sha(path) for path in (
            snapshot_file, primary_file, wave_manifest, geography / "geographic_scores.csv",
            geography / "geographic_diagnostics.json")},
    }
    (output / "precision_stability.json").write_text(json.dumps(record, indent=2, allow_nan=False) + "\n")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source-root", "measurement-cache", "milestone", "wave-manifest", "output-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--paper-source", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    record = verify(args.source_root.resolve(), args.paper_source.resolve(),
                    args.measurement_cache.resolve(), args.milestone.resolve(),
                    args.wave_manifest.resolve(), args.output_dir.resolve())
    print(json.dumps({name: record[name] for name in
                     ("state", "steps_per_chain", "checkpoint_scores_linked_to_trace",
                      "terminal_measurements_recomputed")}))


if __name__ == "__main__":
    main()
