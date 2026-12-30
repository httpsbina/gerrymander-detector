"""Compute majority thresholds, scan statistics, and rare draw identities."""

import argparse
import json
from pathlib import Path
import pickle
from fractions import Fraction
import warnings

import arviz as az
import geopandas as gpd
import numpy as np
import pandas as pd

from inputs import HERE, NAMES, ROOT, STATES, blocks, checked, sha, sources
from historical import WIDTHS, count_window, log_odds_tips, proportional_tips, rational_tips
from scan import BASELINE, CAMPAIGN, DENOMINATOR, GRID, PAIRED, TARGETS, checked_table, log_odds, read_state, shifted_seats, verify_curves


def continuous_scan(tips, width, exact_row):
    sorted_t = np.sort(tips, axis=1)
    max_count = np.zeros(len(tips), dtype=int)
    start = np.full(len(tips), .4)
    length = width / 100
    uncertain = (np.abs(sorted_t - .4).min(axis=1) < 1e-13) | (
        np.abs(sorted_t - .6).min(axis=1) < 1e-13)
    for offset in range(sorted_t.shape[1]):
        starts = sorted_t[:, :sorted_t.shape[1] - offset]
        ends = sorted_t[:, offset:]
        plausible = (starts >= .4) & (ends < .6)
        uncertain |= (plausible & (np.abs(ends - starts - length) < 1e-13)).any(axis=1)
        inside = plausible & ((ends - starts) < length)
        rows = inside.any(axis=1)
        max_count[rows] = offset + 1
        start[rows] = np.minimum(starts[rows, inside[rows].argmax(axis=1)], .6 - length)
    for row in np.flatnonzero(uncertain):
        max_count[row], percentage, _ = count_window(exact_row(row), width)
        start[row] = percentage / 100
    return max_count, start * 100


def draw_rows(cfg, manifest, traced):
    result = {}
    for cohort, group in cfg["groups"].items():
        spec = manifest["experiments"][group]
        chain = traced[traced[cfg["cohort"]] == cohort]
        order = {seed: i for i, seed in enumerate(spec["seeds"])}
        chain = chain.assign(position=chain.seed.map(order)).sort_values(["position", "step"])
        if chain.position.isna().any():
            raise ValueError("Unrecognized checkpoint seeds")
        result[cohort] = chain[["seed", "step", "plan_hash"]].reset_index(drop=True)
    return result


def draw_check(state, cfg, manifest, hashes, cohort, row, frame, vote):
    group = cfg["groups"][cohort]
    spec = manifest["experiments"][group]
    seed, boundary = int(row.seed), int(row.step) + 1
    transition, = spec["platform_transitions"]
    receipt = json.loads(checked(ROOT / transition["path"], transition["sha256"]).read_text())
    switch = next(x["first_new_segment_step"] for x in receipt["chains"] if x["seed"] == seed)
    tag = f"{spec['epsilon']:g}".replace(".", "p")
    path = (CAMPAIGN / "source_histories" / group if boundary < switch
            else CAMPAIGN / "verification" / group / "native_boundary")
    path = path / "checkpoints" / f"{spec['prefix']}_checkpoint_eps{tag}_seed{seed}_next{boundary}.pkl"
    with checked(ROOT / path, hashes[str(path)]).open("rb") as f:
        rec = pickle.load(f)
    if rec["plan_hash"] != row.plan_hash:
        raise ValueError("Rare draw does not match archived assignment")
    units = gpd.read_file(ROOT / spec["dataset"], layer="precincts",
                          columns=["UNIQUE_ID"], ignore_geometry=True)
    idx = units.set_index("UNIQUE_ID").index.get_indexer(frame.UNIT)
    if (idx < 0).any():
        raise ValueError("Rare plan has incomplete block coverage")
    labels = np.array([rec["assignment"][node] for node in range(len(units))], dtype=int)[idx]
    if set(labels) != set(range(1, cfg["districts"] + 1)):
        raise ValueError("Rare plan district labels are incomplete")
    return log_odds_tips(vote[:, 0], vote[:, 1], labels, cfg["districts"])


def grid_metrics(curves, seats):
    wins = curves >= seats
    majority = np.where(wins.any(axis=1), GRID[wins.argmax(axis=1)], np.nan)
    eligible_gains = {}
    for width in WIDTHS:
        lag = int(width * 2)
        gains = curves[:, lag:] - curves[:, :-lag]
        eligible_gains[width] = (gains.max(axis=1), GRID[gains.argmax(axis=1)])
    return majority, eligible_gains


def diagnostic(values, chains):
    if len(np.unique(values)) == 1 or not np.isfinite(values).all():
        return dict(rhat=None, bulk_ess=None, tail_ess=None, mcse=None)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        matrix = values.reshape(chains, -1)
        out = {"rhat": az.rhat(matrix, method="rank"), "bulk_ess": az.ess(matrix, method="bulk"),
               "tail_ess": az.ess(matrix, method="tail"), "mcse": az.mcse(matrix, method="mean")}
    return {k: float(v) if np.isfinite(v) else None for k, v in out.items()}


def summarize(state, contest, swing, cohort, frame, chains):
    result = []
    fields = ["parity_seats", "majority_grid_first_win_pct", "grid_maximum_1_5",
              "grid_window_start_1_5_pct"]
    if swing == "proportional":
        fields += ["majority_tipping_pct", "continuous_maximum_1_5", "continuous_witness_1_5_pct"]
    for scope, values, n_chains in [("Cohort", frame, chains), *(
            (f"Seed {seed}", group, 1) for seed, group in frame.groupby("seed"))]:
        for field in fields:
            v = values[field].to_numpy()
            valid = v[np.isfinite(v)]
            if not len(valid):
                quantiles = [None] * 3
            else:
                quantiles = np.quantile(valid, [.05, .5, .95]).tolist()
            result.append({
                "state": state, "contest": contest, "swing": swing, "cohort": cohort,
                "scope": scope, "quantity": field, "draws": len(v), "above_grid_censored": len(v) - len(valid),
                "q05": quantiles[0], "median": quantiles[1], "q95": quantiles[2],
                **(diagnostic(v, n_chains) if n_chains > 1
                   else dict(rhat=None, bulk_ess=None, tail_ess=None, mcse=None)),
            })
    return result


def curve_sources(swing, state, cfg):
    if swing == "log_odds":
        for contest, enacted, curves in log_odds(state, cfg):
            yield contest, enacted, curves, {}
        return
    models, _, groups = read_state(state, cfg)
    for i, model in enumerate(models):
        contest = model["office"]
        if contest not in cfg["headlines"]:
            continue
        curves, details = {}, {}
        for group, votes in groups:
            d, r = votes[:, :, i, :].transpose(2, 0, 1)
            total_d, total_r = d[0].sum(), r[0].sum()
            curves[group] = np.stack([shifted_seats(votes[:, :, i, :], [total_d, total_r],
                                                    target, DENOMINATOR) for target in TARGETS], axis=1)
            tips = proportional_tips(d, r, total_d, total_r)
            data = {"majority_tipping_pct": np.sort(tips, axis=1)[:, cfg["districts"] // 2] * 100,
                    "tips": np.sort(tips, axis=1) * 100}
            for w in WIDTHS:
                gain, start = continuous_scan(tips, w, lambda row: rational_tips(d[row], r[row], total_d, total_r))
                width = f"{w:g}".replace(".", "_")
                data[f"continuous_maximum_{width}"] = gain
                data[f"continuous_witness_{width}_pct"] = start
            details[group] = data
        yield contest, None, curves, details


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--swing", choices=["proportional", "log_odds"], required=True)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    swing = args.swing
    folder, hist_file, hash_field = ((BASELINE, "vote_share_grid.csv", "results_sha256")
                                    if swing == "proportional" else
                                    (PAIRED, "paired_ranks.csv", "output_sha256"))
    previous = checked_table(folder, hist_file, hash_field)
    previous_derived = HERE / "historical"
    historical_report = json.loads((previous_derived / "provenance.json").read_text())
    historical_curves = pd.read_csv(checked(previous_derived / "map_curves.csv",
                                          historical_report["output_sha256"]["map_curves.csv"]))
    summaries, draws, threshold_rows, rare, rare_tips = [], [], [], [], []
    for state, cfg in STATES.items():
        manifest, traced, hashes, models = sources(state)
        ids = draw_rows(cfg, manifest, traced)
        for contest, enacted, curves, continuous in curve_sources(swing, state, cfg):
            new = historical_curves[(historical_curves.state == state) &
                  (historical_curves["map"] == NAMES[state][1]) & (historical_curves.contest == contest) &
                  (historical_curves.swing == swing)].sort_values("target_share_pct")
            if not np.array_equal(new.target_share_pct, GRID):
                raise ValueError("Historical comparison is incomplete")
            true_curve = new.D_seats.to_numpy()
            if enacted is not None:
                np.testing.assert_array_equal(enacted, true_curve)
            _, true_grid = grid_metrics(true_curve[None, :], cfg["districts"] // 2 + 1)
            for cohort, curve in curves.items():
                compare = previous[(previous.state == state) & (previous.contest == contest) & (previous.cohort == cohort)]
                verify_curves(curve, true_curve, compare, swing)
                frame = ids[cohort].copy()
                majority, gains = grid_metrics(curve, cfg["districts"] // 2 + 1)
                frame["parity_seats"] = curve[:, 20]
                frame["majority_grid_first_win_pct"] = majority
                for w, (gain, start) in gains.items():
                    width = f"{w:g}".replace(".", "_")
                    frame[f"grid_maximum_{width}"], frame[f"grid_window_start_{width}_pct"] = gain, start
                for key, values in continuous.get(cohort, {}).items():
                    if key == "tips":
                        for k, (lo, mid, hi) in enumerate(np.quantile(values, [.05, .5, .95], axis=0).T, start=1):
                            threshold_rows.append({"state": state, "contest": contest, "cohort": cohort,
                                                   "ordered_district": k, "q05": lo, "median": mid, "q95": hi})
                    else:
                        frame[key] = values
                for key, value in [("state", state), ("contest", contest), ("cohort", cohort)]:
                    frame[key] = value
                summaries.extend(summarize(state, contest, swing, cohort, frame,
                                           len(manifest["experiments"][cfg["groups"][cohort]]["seeds"])))
                draws.append(frame)
                if state != "tx" or swing != "log_odds":
                    continue
                indices = np.flatnonzero(frame.grid_maximum_1_5 >= true_grid[1.5][0][0])
                for j in indices:
                    row = frame.iloc[j]
                    record = {k: row[k] for k in ("contest", "cohort", "seed", "step", "plan_hash",
                                                  "grid_maximum_1_5", "grid_window_start_1_5_pct")}
                    rare.append(record)
                    blocks_frame, votes = blocks(state, hashes, models)
                    selected = [m["office"] for m in models].index(contest)
                    tips = draw_check(state, cfg, manifest, hashes, cohort, row, blocks_frame, votes[:, selected, :])
                    if not np.array_equal((np.array(tips)[:, None] < GRID[None, :] / 100).sum(axis=0), curve[j]):
                        raise ValueError("Rare plan roots failed to reproduce its curve")
                    for district, tip in enumerate(tips, start=1):
                        rare_tips.append({**record, "district": district, "tipping_share_pct": 100 * tip})
            union = pd.concat([f for f in draws if f.iloc[0].state == state and f.iloc[0].contest == contest])
            chains = sum(len(v["seeds"]) for v in manifest["experiments"].values())
            # Pooled chain order is preserved by concatenating the cohort draw tables.
            summaries.extend(row for row in summarize(state, contest, swing, "Pooled", union, chains)
                             if row["scope"] == "Cohort")
    args.output.mkdir()
    for filename, rows in [("reference_diagnostics", summaries), ("reference_draws", pd.concat(draws)),
                           ("reference_ordered_thresholds", threshold_rows), ("rare_draws", rare),
                           ("rare_draw_thresholds", rare_tips)]:
        if len(rows):
            pd.DataFrame(rows).to_csv(args.output / f"{filename}.csv", index=False)
    receipt = {"swing": swing, "scorer_sha256": sha(__file__),
               "plan_sha256": sha(HERE / "ANALYSIS_PLAN.md"), "source_histograms_sha256": sha(folder / hist_file),
               "output_sha256": {p.name: sha(p) for p in sorted(args.output.iterdir())}}
    (args.output / "provenance.json").write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
