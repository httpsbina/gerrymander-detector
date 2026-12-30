"""Apply paired county vote deviations or cross contest turnout on the saved maps."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.special import logit

from inputs import HERE, STATES, blocks, sha, sources
from robustness import aggregate_saved, margin, statewide_share
from scan import GRID


def county_scenarios(frame, votes):
    county, keys = pd.factorize(frame.COUNTY_FIPS, sort=True)
    d, r = votes[:, 0, :].T
    turnout = (d + r).astype(float)
    county_d = np.stack([np.bincount(county, weights=values) for values in votes[:, :, 0].T])
    county_r = np.stack([np.bincount(county, weights=values) for values in votes[:, :, 1].T])
    if (county_d <= 0).any() or (county_r <= 0).any():
        raise ValueError("County change is undefined")
    delta = np.diff(logit(county_d / (county_d + county_r)), axis=0)[0]
    county_turnout = county_d[0] + county_r[0]
    centered = delta - np.average(delta, weights=county_turnout)
    audit = pd.DataFrame({"county_fips": keys, "raw_log_odds_difference": delta,
                          "centered_log_odds_difference": centered, "baseline_turnout": county_turnout})
    with np.errstate(divide="ignore", invalid="ignore"):
        base = np.where(turnout > 0, np.log(d) - np.log(r), 0.)
    scenarios = [(f"county_difference_{scale:+g}", base + scale * centered[county], turnout,
                  {"scale": scale}) for scale in (-1, -.5, 0, .5, 1)]
    return scenarios, audit


def turnout_scenarios(frame, votes):
    county = pd.factorize(frame.COUNTY_FIPS, sort=True)[0]
    unit = pd.factorize(frame.UNIT, sort=True)[0]
    turnout = votes.sum(axis=-1).astype(float)
    offices = ["president", "governor"]
    out = []
    for i, office in enumerate(offices):
        dem = votes[:, i, 0]
        share = np.divide(dem, turnout[:, i], out=np.zeros(len(frame)), where=turnout[:, i] > 0)
        missing = turnout[:, i] == 0
        uv, ud = np.bincount(unit, weights=turnout[:, i]), np.bincount(unit, weights=dem)
        cv, cd = np.bincount(county, weights=turnout[:, i]), np.bincount(county, weights=dem)
        from_unit = missing & (uv[unit] > 0)
        from_county = missing & ~from_unit
        share[from_unit] = ud[unit[from_unit]] / uv[unit[from_unit]]
        if (cv[county[from_county]] == 0).any():
            raise ValueError("Missing share even at county level")
        share[from_county] = cd[county[from_county]] / cv[county[from_county]]
        for j, name in enumerate(offices):
            weights = turnout[:, j]
            audit = {"share_office": office, "turnout_office": name,
                     "modeled_turnout": int(weights.sum()),
                     "fallback_unit_turnout": int(weights[from_unit].sum()),
                     "fallback_county_turnout": int(weights[from_county].sum())}
            out.append((f"{office}_shares_{name}_turnout", logit(share), weights, audit))
    return out, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", choices=["tx", "nc"])
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    state, cfg = args.state, STATES[args.state]
    manifest, reference, files, models = sources(state)
    frame, votes = blocks(state, files, models)
    scenarios, county = (county_scenarios(frame, votes) if state == "tx" else turnout_scenarios(frame, votes))
    units, keys = pd.factorize(frame.UNIT, sort=True)
    labels = [frame[x].to_numpy(dtype=int) for x in ("DISTRICT_2023", "DISTRICT_2025")]
    columns, enacted = {}, {}
    for name, odds, turnout, _ in scenarios:
        print(f"Calibrating {name}", flush=True)
        scores = []
        for target in GRID:
            shift = brentq(lambda x: statewide_share(odds, turnout, x) - target / 100,
                           -40, 40, xtol=1e-14)
            adjusted = margin(odds, turnout, shift)
            if abs((1 + adjusted.sum() / turnout.sum()) / 2 - target / 100) > 1e-13:
                raise ValueError("Scenario calibration differs")
            columns[name, target] = np.bincount(units, weights=adjusted, minlength=len(keys))
            seats = []
            for district in labels:
                margins = np.bincount(district, weights=adjusted)[1:]
                if (np.abs(margins) < 1e-7).any():
                    raise ValueError("Numerically unresolved enacted tie")
                seats.append((margins > 0).sum())
            scores.append(seats)
        enacted[name] = np.array(scores).T
    curves = aggregate_saved(state, cfg, manifest, reference, files, pd.DataFrame(columns, index=keys))
    rows, grid_rows = [], []
    for i, (name, _, _, info) in enumerate(scenarios):
        subset = slice(i * len(GRID), (i + 1) * len(GRID))
        old, new = enacted[name]
        own = [int((plan[3:] - plan[:-3]).max()) for plan in (old, new)]
        for cohort, scores in [("Pooled", np.concatenate(list(curves.values()))), *curves.items()]:
            scores = scores[:, subset]
            maximum = (scores[:, 3:] - scores[:, :-3]).max(axis=1)
            won = scores > cfg["districts"] // 2
            first = np.where(won.any(axis=1), GRID[won.argmax(axis=1)], np.nan)
            head = {"state": state, "scenario": name, "cohort": cohort, "draws": len(scores)}
            rows.append({**head, **info, "old_parity": old[20], "new_parity": new[20],
                         "median_parity": np.median(scores[:, 20]),
                         "old_grid_majority": next((x for x, y in zip(GRID, old) if y > cfg["districts"] // 2), None),
                         "new_grid_majority": next((x for x, y in zip(GRID, new) if y > cfg["districts"] // 2), None),
                         "median_grid_majority": np.nanmedian(first), "majority_censored": np.isnan(first).sum(),
                         "old_maximum": own[0], "new_maximum": own[1],
                         "median_reference_maximum": np.median(maximum), "largest_reference_maximum": maximum.max(),
                         "draws_matching_old_maximum": (maximum >= own[0]).sum(),
                         "draws_matching_new_maximum": (maximum >= own[1]).sum()})
            for j, target in enumerate(GRID):
                grid_rows.append({**head, "target_share_pct": target, "old_seats": old[j], "new_seats": new[j],
                                  "ensemble_median": np.median(scores[:, j]),
                                  "at_or_below_old": (scores[:, j] <= old[j]).sum(),
                                  "at_or_below_new": (scores[:, j] <= new[j]).sum()})
    args.output.mkdir()
    pd.DataFrame(rows).to_csv(args.output / "scenarios.csv", index=False)
    pd.DataFrame(grid_rows).to_csv(args.output / "scenario_curves.csv", index=False)
    if county is not None:
        county.to_csv(args.output / "county_offsets.csv", index=False)
    report = {"state": state, "scorer_sha256": sha(__file__), "plan_sha256": sha(HERE / "ANALYSIS_PLAN.md"),
              "output_sha256": {p.name: sha(p) for p in sorted(args.output.iterdir())},
              "specification": "Calculate each scenario and each draw's maximum before comparing. "
                               "All maps receive the same calibrated block votes in a given scenario."}
    (args.output / "provenance.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
