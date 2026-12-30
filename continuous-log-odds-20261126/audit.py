"""Resolve exact-width reference exceedances from grid bounds and targeted roots."""

import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "redraw-comparison-20261124"
sys.path.insert(0, str(SOURCE))
from ensemble import draw_check
from inputs import NAMES, STATES, blocks, checked, sha, sources

TOLERANCE_PP = 1e-8


def load(folder, filename):
    receipt = json.loads((folder / "provenance.json").read_text())
    return pd.read_csv(checked(folder / filename, receipt["output_sha256"][filename]),
                       dtype={"cohort": str})


def maximum(tips):
    """Count thresholds in [start, start+1.5) within [40, 60]."""
    ordered = np.sort(np.asarray(tips) * 100)
    first, last = ordered[:, None], ordered[None, :]
    width = last - first
    rank = np.arange(len(ordered))
    size = rank[None, :] - rank[:, None] + 1
    epsilon = TOLERANCE_PP
    lower = (first - epsilon >= 40) & (last + epsilon < 60) & (width + 2 * epsilon < 1.5)
    upper = (first + epsilon >= 40) & (last - epsilon < 60) & (width - 2 * epsilon < 1.5)
    minimum = int(size[lower].max(initial=0))
    ceiling = int(size[upper].max(initial=0))
    if minimum != ceiling:
        raise ValueError("District roots are too close to a decision boundary")
    return minimum


def compare(draws, threshold, root_at):
    # A 1.5-point window contains its 1.5-grid subfamily and is contained in
    # a 2-point anchored grid window. This is true at either search boundary.
    low = draws.grid_maximum_1_5.to_numpy(dtype=int).copy()
    high = draws.grid_maximum_2.to_numpy(dtype=int).copy()
    if (low > high).any():
        raise ValueError("Archived bounds are inconsistent")
    relevant = ((low < threshold) & (high >= threshold)) | (high > low.max())
    evaluated = []
    for index in np.flatnonzero(relevant):
        row = draws.iloc[index]
        gain = root_at(row)
        if not low[index] <= gain <= high[index]:
            raise ValueError("Continuous gain lies outside its grid bounds")
        evaluated.append({"cohort": row.cohort, "seed": int(row.seed), "step": int(row.step),
                          "plan_hash": row.plan_hash, "grid_lower": int(low[index]),
                          "grid_upper": int(high[index]), "continuous_gain": gain})
        low[index] = high[index] = gain
    if (low >= threshold).sum() != (high >= threshold).sum() or low.max() != high.max():
        raise ValueError("Proposed root checks did not resolve the comparison")
    return low, high, evaluated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    frozen = load(SOURCE / "log_odds", "reference_draws.csv")
    historical = load(SOURCE / "historical", "map_summary.csv")
    district = load(SOURCE / "historical", "district_tipping_shares.csv")
    summary, resolved = [], []
    for state, cfg in STATES.items():
        manifest, archived, hashes, models = sources(state)
        frame, votes = blocks(state, hashes, models)
        for i, model in enumerate(models):
            contest = model["office"]
            new = NAMES[state][1]
            plan, = historical[(historical.state == state) & (historical.contest == contest)
                               & (historical.swing == "log_odds") & (historical.width_pp == 1.5)
                               & (historical["map"] == new)].to_dict("records")
            tips = district[(district.state == state) & (district.contest == contest)
                            & (district.swing == "log_odds") & (district["map"] == new)].tipping_share_pct
            threshold = maximum(tips.to_numpy() / 100)
            if threshold != plan["continuous_gain"]:
                raise ValueError("Enacted tipping points disagree with the archived scan")
            scores = frozen[(frozen.state == state) & (frozen.contest == contest)].reset_index(drop=True)
            keys = ["cohort", "seed", "step", "plan_hash"]
            source = archived.rename(columns={cfg["cohort"]: "cohort"})
            if len(scores) != len(source) or len(scores.merge(source[keys], on=keys, validate="one_to_one")) != len(source):
                raise ValueError("Frozen reference draw coverage differs")
            cache = {}

            def replay(row):
                key = (int(row.seed), int(row.step))
                if key not in cache:
                    cache[key] = maximum(draw_check(state, cfg, manifest, hashes, row.cohort,
                                                    row, frame, votes[:, i, :]))
                return cache[key]

            for cohort, subset in [("Pooled", scores), *scores.groupby("cohort")]:
                low, high, examined = compare(subset, threshold, replay)
                base = {"state": state, "contest": contest, "cohort": cohort}
                summary.append({**base, "enacted_gain": threshold, "draws": len(subset),
                                "reference_maximum": int(low.max()), "reference_median_lower": np.median(low),
                                "reference_median_upper": np.median(high),
                                "matching_or_exceeding": int((low >= threshold).sum()),
                                "root_checks": len(examined)})
                resolved.extend({**base, **{("draw_cohort" if k == "cohort" else k): v
                                            for k, v in row.items()}} for row in examined)
            print(state, contest, summary[-len(cfg["groups"])-1], flush=True)
    args.output.mkdir()
    pd.DataFrame(summary).to_csv(args.output / "continuous_log_odds_comparison.csv", index=False)
    pd.DataFrame(resolved).to_csv(args.output / "targeted_root_checks.csv", index=False)
    (args.output / "verification.json").write_text(json.dumps({
        "domain_pct": [40, 60], "grid_spacing_pp": .5, "continuous_width_pp": 1.5,
        "root_decision_tolerance_pp": TOLERANCE_PP, "source_draws_sha256": sha(SOURCE / "log_odds/reference_draws.csv"),
        "source_historical_sha256": sha(SOURCE / "historical/map_summary.csv"),
        "code_sha256": sha(__file__), "outputs": {p.name: sha(p) for p in sorted(args.output.iterdir())},
    }, indent=2) + "\n")


if __name__ == "__main__":
    main()
