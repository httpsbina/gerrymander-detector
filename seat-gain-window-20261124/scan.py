"""Compare the steepest short-window seat gains of enacted and sampled plans."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

import arviz as az
import numpy as np
import pandas as pd
from scipy.optimize import brentq

PARENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PARENT / "vote-swing-robustness-20261124"))
from robustness import (
    CAMPAIGN, ROOT, STATES, aggregate_saved, block_inputs, checked, margin, sha, statewide_share,
)
from compare import DENOMINATOR, TARGETS, read_state, shifted_seats

GRID = np.array(list(TARGETS)) * 100 / DENOMINATOR
WIDTHS = (1., 1.5, 2.)
PAIRED = PARENT / "vote-swing-robustness-20261124/results"
BASELINE = PARENT / "vote-share-comparison-20261124/results"
SEED_COUNTS = {"nc": 3, "tx": 4}


def proportional(state, cfg):
    models, enacted_votes, groups = read_state(state, cfg)
    for i, model in enumerate(models):
        enacted = enacted_votes[:, i, :]
        total = enacted.sum(axis=0)
        scores = [shifted_seats(enacted, total, target, DENOMINATOR) for target in TARGETS]
        curves = {group: np.stack([shifted_seats(votes[:, :, i, :], total, target, DENOMINATOR)
                                   for target in TARGETS], axis=1) for group, votes in groups}
        yield model["office"], np.asarray(scores), curves


def log_odds(state, cfg):
    previous = PARENT / f"{state}-election-comparison-20261124/replay"
    report = json.loads(checked(previous / "results.json", cfg["report_sha"]).read_text())
    reference = pd.read_csv(checked(previous / "checkpoint_scores.csv", cfg["scores_sha"]),
                            dtype={cfg["cohort"]: str})
    hashes = report["inputs_sha256" if state == "nc" else "input_sha256"]
    snapshot = CAMPAIGN / f"production/{cfg['milestone']}/primary/snapshot/manifest.json"
    manifest = json.loads(checked(ROOT / snapshot, hashes[str(snapshot)]).read_text())
    if state == "tx":
        models = report["election"]["models"]
    else:
        from paper.score_checkpoint_elections import election_fields
        models = election_fields(report["election_input"]["statewide_votes"], "nc")
    selected = [m for m in models if m["office"] in cfg["headlines"]]
    votes, units, keys, district = block_inputs(state, cfg, hashes, selected)
    columns, enacted_curves = {}, {}
    for i, model in enumerate(selected):
        office = model["office"]
        d, r = votes[:, i, :].T
        turnout = (d + r).astype(float)
        with np.errstate(divide="ignore", invalid="ignore"):
            odds = np.where(turnout > 0, np.log(d) - np.log(r), 0.)
        enacted = []
        for share in GRID:
            shift = brentq(lambda x: statewide_share(odds, turnout, x) - share / 100,
                           -40, 40, xtol=1e-14)
            adjusted = margin(odds, turnout, shift)
            if abs((1 + adjusted.sum() / turnout.sum()) / 2 - share / 100) > 1e-13:
                raise ValueError("Statewide target calibration differs")
            columns[office, share] = np.bincount(units, weights=adjusted, minlength=len(keys))
            enacted_margins = np.bincount(district, weights=adjusted,
                                         minlength=cfg["districts"] + 1)[1:]
            if np.min(np.abs(enacted_margins)) < 1e-7:
                raise ValueError("Numerically unresolved enacted district tie")
            enacted.append((enacted_margins > 0).sum())
        enacted_curves[office] = np.array(enacted)
    adjusted_units = pd.DataFrame(columns, index=keys)
    curves = aggregate_saved(state, cfg, manifest, reference, hashes, adjusted_units)
    for i, model in enumerate(selected):
        office = model["office"]
        subset = slice(i * len(GRID), (i + 1) * len(GRID))
        yield office, enacted_curves[office], {group: values[:, subset] for group, values in curves.items()}


def checked_table(folder, filename, field):
    provenance = json.loads((folder / "provenance.json").read_text())
    return pd.read_csv(checked(folder / filename, provenance[field][filename]), dtype={"cohort": str})


def verify_curves(curve, enacted, expected, swing):
    if (np.diff(curve, axis=1) < 0).any() or (np.diff(enacted) < 0).any():
        raise ValueError("Seat curves must be nondecreasing")
    if expected.empty:
        raise ValueError("Prior comparison is missing")
    suffix = "" if swing == "proportional" else "_log_odds"
    for row in expected.to_dict("records"):
        j, = np.flatnonzero(GRID == row["target_share_pct"])
        hist = np.bincount(curve[:, j], minlength=len(row["histogram" + suffix].split("|")))
        if (enacted[j] != row["enacted" + suffix]
                or "|".join(map(str, hist)) != row["histogram" + suffix]):
            raise ValueError("A scan input did not reproduce the earlier seat distribution")


def event_precision(values, chains):
    if values.all() or not values.any():
        return None, None
    matrix = values.reshape(chains, -1).astype(int)
    return float(az.ess(matrix, method="bulk")), float(az.mcse(matrix, method="mean"))


def scan_group(base, enacted, curve, chains):
    summaries, window_rows = [], []
    for width in WIDTHS:
        lag = int(width * 2)
        gains = curve[:, lag:] - curve[:, :-lag]
        actual = enacted[lag:] - enacted[:-lag]
        max_gain = int(actual.max())
        max_each = gains.max(axis=1)
        hits = max_each >= max_gain
        ess, mcse = event_precision(hits, chains)
        starts = GRID[:-lag]
        strongest = starts[actual == max_gain]
        shared = {"width_pp": width, "draws": len(curve), **base}
        summaries.append({**shared, "kind": "Each plan's maximum", "start_pct": None, "end_pct": None,
                          "enacted_gain": max_gain, "reference_median": float(np.median(max_each)),
                          "reference_max": int(max_each.max()), "at_least_enacted": int(hits.sum()),
                          "tail_pct": 100 * hits.mean(), "bulk_ess": ess, "mcse_fraction": mcse,
                          "enacted_max_starts_pct": "|".join(map(str, strongest)),
                          "gain_histogram": "|".join(map(str, np.bincount(max_each)))})
        for j, start in enumerate(starts):
            gain = gains[:, j]
            hits = gain >= actual[j]
            window_rows.append({**shared, "start_pct": start, "end_pct": start + width,
                                "enacted_gain": int(actual[j]), "reference_median": float(np.median(gain)),
                                "reference_max": int(gain.max()), "at_least_enacted": int(hits.sum()),
                                "tail_pct": 100 * hits.mean(),
                                "gain_histogram": "|".join(map(str, np.bincount(gain)))})
            if base["state"] == "tx" and width == 1.5 and start == 53:
                ess, mcse = event_precision(hits, chains)
                summaries.append({**window_rows[-1], "kind": "Same 53%–54.5% window",
                                  "bulk_ess": ess, "mcse_fraction": mcse, "enacted_max_starts_pct": None})
    return summaries, window_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--swing", choices=["proportional", "log_odds"], required=True)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    swing = args.swing
    if swing == "proportional":
        method = proportional
        source = checked_table(BASELINE, "vote_share_grid.csv", "results_sha256")
        source_name = BASELINE / "vote_share_grid.csv"
    else:
        method = log_odds
        source = checked_table(PAIRED, "paired_ranks.csv", "output_sha256")
        source_name = PAIRED / "paired_ranks.csv"
    summaries, windows = [], []
    for state, cfg in STATES.items():
        for office, enacted, curves in method(state, cfg):
            for cohort, curve in [("Pooled", np.concatenate(list(curves.values()))), *curves.items()]:
                expected = source[(source.state == state) & (source.contest == office) & (source.cohort == cohort)]
                verify_curves(curve, enacted, expected, swing)
                base = {"state": state, "contest": office, "cohort": cohort, "swing": swing}
                chain_count = SEED_COUNTS[state] * (2 if cohort == "Pooled" else 1)
                if len(curve) != chain_count * (cfg["steps"] // 100 - 5):
                    raise ValueError("Unexpected retained checkpoint count in the scan")
                short, all_windows = scan_group(base, enacted, curve, chain_count)
                summaries.extend(short)
                windows.extend(all_windows)
    if Counter(row["state"] for row in summaries) != (
            {"nc": 18, "tx": 108} if swing == "proportional" else {"nc": 18, "tx": 24}):
        raise ValueError("Unexpected scan row counts")
    args.output.mkdir()
    pd.DataFrame(summaries).to_csv(args.output / "scan_summary.csv", index=False)
    pd.DataFrame(windows).to_csv(args.output / "all_windows.csv", index=False)
    record = {"primary_width_pp": 1.5, "widths_pp": WIDTHS, "grid_pct": GRID.tolist(),
              "swing": swing, "prior_histograms": str(source_name.relative_to(PARENT)),
              "prior_histograms_sha256": sha(source_name), "scorer_sha256": sha(__file__),
              "output_sha256": {p.name: sha(p) for p in sorted(args.output.iterdir())},
              "runtime": {"python": sys.version, "numpy": np.__version__, "arviz": az.__version__,
                          "pandas": pd.__version__}}
    (args.output / "provenance.json").write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    main()
