"""Compare proportional vote switching with a uniform block-level log-odds swing."""

import argparse
import json
from pathlib import Path
import pickle
import sys
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.special import expit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vote-share-comparison-20261124"))
from compare import CAMPAIGN, PROJECT, ROOT, STATES, checked, sha
from paper.score_checkpoint_elections import load_votes

TX_ANCHORS = (45, 47.5, 50, 52.5, 53, 53.5, 54, 54.5, 55, 57.5)
BASE = PROJECT / "vote-share-comparison-20261124/results"


def planned_targets(state, office):
    if state == "nc":
        return np.arange(40, 60.5, .5)
    if office in STATES[state]["headlines"]:
        return TX_ANCHORS
    return (50, 53, 54.5)


def statewide_share(party_log_odds, turnout, shift):
    return float((expit(party_log_odds + shift) * turnout).sum() / turnout.sum())


def margin(odds, turnout, shift):
    return (2 * expit(odds + shift) - 1) * turnout


def bracket_threshold(d, r, total_d, total_r):
    share = total_d / (total_d + total_r)
    if d < r:
        return share + (1 - share) * (r - d) / (2 * r)
    return share - share * (d - r) / (2 * d)


def block_inputs(state, cfg, hashes, models):
    cols = [column for model in models for column in model["columns"]]
    archive = next(path for path in hashes if path.endswith("_blocks_csv.zip"))
    master = next(path for path in hashes if path.endswith("blocks_master.csv"))
    master_cols = ["GEOID20", "PRECINCTID", "DISTRICT_2025"]
    if state == "nc":
        master_cols.append("DISTRICT_2023")
    crosswalk = pd.read_csv(checked(ROOT / master, hashes[master]), usecols=master_cols,
                            dtype={"GEOID20": str, "PRECINCTID": str})
    with ZipFile(checked(ROOT / archive, hashes[archive])) as source:
        with source.open(f"{state}_2024_gen_2020_blocks.csv") as stream:
            counts = pd.read_csv(stream, usecols=["GEOID20", *cols], dtype={"GEOID20": str})
    blocks = crosswalk.merge(counts, on="GEOID20", validate="one_to_one")
    if len(blocks) != len(crosswalk) or len(blocks) != len(counts):
        raise ValueError("Incomplete block crosswalk")
    if state == "nc":
        precinct = blocks.PRECINCTID.replace({"WAKE-:-01-07 & WAKE-:-01-07A": "WAKE-:-01-07"})
        blocks["unit"] = precinct + "|" + blocks.DISTRICT_2023.astype(str).str.zfill(2)
        splits = blocks.groupby("unit").DISTRICT_2025.transform("nunique") > 1
        blocks.loc[splits, "unit"] += "|" + "25-" + blocks.loc[splits, "DISTRICT_2025"].astype(str).str.zfill(2)
    else:
        blocks["unit"] = blocks.PRECINCTID
    unit_code, unit_keys = pd.factorize(blocks.unit, sort=True)
    district = blocks.DISTRICT_2025.to_numpy(dtype=int)
    if set(district) != set(range(1, cfg["districts"] + 1)):
        raise ValueError("Incomplete enacted block coverage")
    return blocks[cols].to_numpy(dtype=np.int64).reshape(len(blocks), len(models), 2), unit_code, unit_keys, district


def scenarios(state, cfg, models, inputs):
    blocks, unit, keys, district = inputs
    n_districts = cfg["districts"]
    units = {}
    enacted = []
    details = []
    thresholds = []
    for i, model in enumerate(models):
        office = model["office"]
        d, r = blocks[:, i, :].T
        turnout = (d + r).astype(float)
        with np.errstate(divide="ignore", invalid="ignore"):
            odds = np.where(turnout > 0, np.log(d) - np.log(r), 0.)
        def share_at(shift):
            return statewide_share(odds, turnout, shift)
        np.testing.assert_allclose(share_at(0), d.sum() / turnout.sum(), atol=1e-14, rtol=0)
        orig_d = np.bincount(district, weights=d, minlength=n_districts + 1)[1:]
        orig_r = np.bincount(district, weights=r, minlength=n_districts + 1)[1:]
        for target in planned_targets(state, office):
            target = float(target)
            shift = brentq(lambda x: share_at(x) - target / 100, -40, 40, xtol=1e-14)
            achieved = share_at(shift)
            if abs(achieved - target / 100) > 1e-13:
                raise ValueError("Statewide share calibration failed")
            m = margin(odds, turnout, shift)
            sc = (office, target)
            units[sc] = np.bincount(unit, weights=m, minlength=len(keys))
            if not np.isclose(units[sc].sum(), turnout.sum() * (2 * achieved - 1),
                              atol=1e-6, rtol=0):
                raise ValueError(f"Aggregated vote margins disagree with calibration: {state}/{office}/{target}")
            enacted_margin = np.bincount(district, weights=m, minlength=n_districts + 1)[1:]
            if (np.abs(enacted_margin) < 1e-7).any():
                raise ValueError("Numerically unresolved enacted tie")
            enacted.append(int((enacted_margin > 0).sum()))
            details.append({"contest": office, "target_share_pct": target, "log_odds_shift": shift,
                            "original_share_pct": 100 * share_at(0),
                            "single_party_block_vote_pct": 100 * turnout[(d == 0) | (r == 0)].sum() / turnout.sum()})
        if office in cfg["headlines"]:
            for did, vd, vr in zip(range(1, n_districts + 1), orig_d, orig_r):
                selected = district == did
                district_odds, district_turnout = odds[selected], turnout[selected]
                shift = brentq(lambda x: statewide_share(district_odds, district_turnout, x) - .5,
                               -40, 40, xtol=1e-12)
                if abs(statewide_share(district_odds, district_turnout, shift) - .5) > 1e-12:
                    raise ValueError("District tipping point failed calibration")
                thresholds.append({"state": state, "contest": office, "district": did,
                                   "proportional_tipping_share_pct": 100 * bracket_threshold(vd, vr, d.sum(), r.sum()),
                                   "log_odds_tipping_share_pct": 100 * share_at(shift)})
    return pd.DataFrame(units, index=keys), enacted, details, thresholds


def aggregate_saved(state, cfg, manifest, reference, hashes, adjusted):
    rows = {}
    for cohort, group in cfg["groups"].items():
        spec = manifest["experiments"][group]
        dataset = checked(ROOT / spec["dataset"], hashes[spec["dataset"]])
        frame = gpd.read_file(dataset, layer="precincts", columns=["UNIQUE_ID"], ignore_geometry=True)
        if not frame.UNIQUE_ID.is_unique or set(frame.UNIQUE_ID) != set(adjusted.index):
            raise ValueError("Adjusted vote geography differs")
        weights = np.ascontiguousarray(adjusted.loc[frame.UNIQUE_ID].to_numpy().T)
        transition, = spec["platform_transitions"]
        receipt = json.loads(checked(ROOT / transition["path"], transition["sha256"]).read_text())
        switches = {c["seed"]: c["first_new_segment_step"] for c in receipt["chains"]}
        cohort_rows = reference[reference[cfg["cohort"]] == cohort]
        tag = f"{spec['epsilon']:g}".replace(".", "p")
        counts = []
        for seed in spec["seeds"]:
            expected = cohort_rows[cohort_rows.seed == seed].sort_values("step")
            if not np.array_equal(expected.step, np.arange(599, spec["steps"], 100)):
                raise ValueError("Missing archived draw")
            print(f"{state.upper()} {cohort} seed {seed}", flush=True)
            for row in expected.itertuples():
                boundary = row.step + 1
                path = (CAMPAIGN / "source_histories" / group if boundary < switches[seed]
                        else CAMPAIGN / "verification" / group / "native_boundary")
                path = path / "checkpoints" / f"{spec['prefix']}_checkpoint_eps{tag}_seed{seed}_next{boundary}.pkl"
                with checked(ROOT / path, hashes[str(path)]).open("rb") as stream:
                    draw = pickle.load(stream)
                if (draw["plan_hash"], draw["seed"], draw["next_step"]) != (row.plan_hash, seed, boundary):
                    raise ValueError("Archived draw identity differs")
                labels = np.fromiter((draw["assignment"][i] for i in range(len(frame))), dtype=np.intp)
                district = np.stack([np.bincount(labels, weights=w, minlength=cfg["districts"] + 1)[1:]
                                     for w in weights])
                if (np.abs(district) < 1e-7).any():
                    raise ValueError(f"Numerically unresolved ensemble tie in {path}")
                counts.append((district > 0).sum(axis=1))
        rows[cohort] = np.stack(counts)
    if sum(len(counts) for counts in rows.values()) != len(reference):
        raise ValueError("Incomplete draw coverage")
    return rows


def compare_state(state, cfg):
    previous = PROJECT / f"{state}-election-comparison-20261124/replay"
    report = json.loads(checked(previous / "results.json", cfg["report_sha"]).read_text())
    reference = pd.read_csv(checked(previous / "checkpoint_scores.csv", cfg["scores_sha"]),
                            dtype={cfg["cohort"]: str})
    hashes = report["inputs_sha256" if state == "nc" else "input_sha256"]
    snapshot = CAMPAIGN / f"production/{cfg['milestone']}/primary/snapshot/manifest.json"
    manifest = json.loads(checked(ROOT / snapshot, hashes[str(snapshot)]).read_text())
    first = next(iter(manifest["experiments"].values()))
    check = {}
    original_votes, original, _, _ = load_votes(ROOT, state, ROOT / first["dataset"], check)
    if any(hashes.get(path) != digest for path, digest in check.items()):
        raise ValueError("Original vote model checksums differ")
    selected = [i for i, m in enumerate(original) if state == "tx" or m["office"] in cfg["headlines"]]
    models = [original[i] for i in selected]
    inputs = block_inputs(state, cfg, hashes, models)
    blocks, unit_codes, keys, _ = inputs
    frame = gpd.read_file(ROOT / first["dataset"], layer="precincts", columns=["UNIQUE_ID"], ignore_geometry=True)
    order = keys.get_indexer(frame.UNIQUE_ID)
    if len(keys) != len(frame) or (order < 0).any():
        raise ValueError("Missing original units in block crosswalk")
    raw_totals = np.stack([np.bincount(unit_codes, weights=w, minlength=len(keys))[order]
                           for w in blocks.reshape(len(blocks), -1).T], axis=1)
    np.testing.assert_array_equal(raw_totals, original_votes[:, selected, :].reshape(len(frame), -1))
    adjusted, enacted, details, tips = scenarios(state, cfg, models, inputs)
    rows = aggregate_saved(state, cfg, manifest, reference, hashes, adjusted)
    summaries = []
    for cohort, samples in [("Pooled", np.concatenate(list(rows.values()))), *rows.items()]:
        for i, item in enumerate(details):
            values, score = samples[:, i], enacted[i]
            below, tied = int((values < score).sum()), int((values == score).sum())
            q05, median, q95 = np.quantile(values, [.05, .5, .95], method="inverted_cdf")
            summaries.append({"state": state, "cohort": cohort, **item, "enacted": score,
                              "q05_log_odds": int(q05), "median": int(median), "q95_log_odds": int(q95),
                              "histogram_log_odds": "|".join(
                                  map(str, np.bincount(values, minlength=cfg["districts"] + 1))),
                              "below": below, "tied": tied, "draws": len(values),
                              "at_or_below_pct": 100 * (below + tied) / len(values)})
    return summaries, tips


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    baseline_report = json.loads((BASE / "provenance.json").read_text())
    baseline_path = checked(BASE / "vote_share_grid.csv", baseline_report["results_sha256"]["vote_share_grid.csv"])
    baseline = pd.read_csv(baseline_path, dtype={"cohort": str})
    rows, tipping = [], []
    for state, cfg in STATES.items():
        state_rows, thresholds = compare_state(state, cfg)
        rows.extend(state_rows)
        tipping.extend(thresholds)
    columns = ["state", "cohort", "contest", "target_share_pct"]
    paired = pd.DataFrame(rows).merge(baseline[columns + ["enacted", "median", "at_or_below_pct", "draws",
                                                      "q05", "q95", "histogram"]].rename(columns={
        "q05": "q05_proportional", "q95": "q95_proportional", "histogram": "histogram_proportional"}),
                                     on=columns, validate="one_to_one", suffixes=("_log_odds", "_proportional"))
    if len(paired) != len(rows) or not (paired.draws_log_odds == paired.draws_proportional).all():
        raise ValueError("Mismatched scenario replay coverage")
    args.output.mkdir()
    paired.to_csv(args.output / "paired_ranks.csv", index=False)
    pd.DataFrame(tipping).to_csv(args.output / "enacted_district_tipping_points.csv", index=False)
    record = {"scorer_sha256": sha(__file__), "baseline_grid_sha256": sha(baseline_path),
              "prior_vote_replays": STATES, "python": sys.version, "numpy": np.__version__,
              "pandas": pd.__version__, "output_sha256": {p.name: sha(p) for p in args.output.iterdir()},
              "numerical_tie_tolerance_two_party_votes": 1e-7,
              "method": "Apply a common log-odds shift to each block with turnout fixed. "
                        "One-party blocks retain their recorded share. Calibrate the shift to a common statewide share "
                        "and aggregate the same adjusted block margins to all simulated and enacted plans."}
    (args.output / "provenance.json").write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    main()
