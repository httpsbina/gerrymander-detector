"""Bound how much Texas split-unit votes can move enacted parity seat counts."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.special import expit

from robustness import PROJECT, STATES, block_inputs, checked, sha, statewide_share


def bounds(counts, unit_code, district, unit_districts, split_units, n_districts):
    """Allow each vote in a split unit to go to any district touching the unit."""
    dem, rep = counts.T
    variable = np.isin(unit_code, split_units)
    fixed = np.bincount(district[~variable], weights=(dem - rep)[~variable],
                        minlength=n_districts + 1)[1:]
    dem_by_unit = np.bincount(unit_code, weights=dem)
    rep_by_unit = np.bincount(unit_code, weights=rep)
    touched = unit_districts[unit_districts.unit.isin(split_units)]
    max_dem = np.bincount(touched.district, weights=dem_by_unit[touched.unit],
                         minlength=n_districts + 1)[1:]
    max_rep = np.bincount(touched.district, weights=rep_by_unit[touched.unit],
                         minlength=n_districts + 1)[1:]
    unit_margin = dem_by_unit - rep_by_unit
    whole_low = fixed + np.bincount(touched.district, weights=np.minimum(unit_margin[touched.unit], 0),
                                    minlength=n_districts + 1)[1:]
    whole_high = fixed + np.bincount(touched.district, weights=np.maximum(unit_margin[touched.unit], 0),
                                     minlength=n_districts + 1)[1:]
    observed = np.bincount(district, weights=dem - rep, minlength=n_districts + 1)[1:]
    low, high = fixed - max_rep, fixed + max_dem
    if (observed < low - 1e-7).any() or (observed > high + 1e-7).any():
        raise ValueError("Observed block assignment lies outside the bounds")
    if (whole_low < low - 1e-7).any() or (whole_high > high + 1e-7).any():
        raise ValueError("Whole-unit bounds exceed the arbitrary-vote bounds")
    return observed, low, high, whole_low, whole_high, (dem[variable] + rep[variable]).sum()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    cfg = STATES["tx"]
    source = PROJECT / "tx-election-comparison-20261124/replay/results.json"
    prior = json.loads(checked(source, cfg["report_sha"]).read_text())
    models = prior["election"]["models"]
    votes, codes, keys, district = block_inputs("tx", cfg, prior["input_sha256"], models)
    touches = pd.DataFrame({"unit": codes, "district": district}).drop_duplicates()
    split_units = touches.groupby("unit").size().loc[lambda counts: counts > 1].index.to_numpy()
    rows, states = [], []
    for index, model in enumerate(models):
        office = model["office"]
        dem, rep = votes[:, index, :].T
        turnout = dem + rep
        share = dem.sum() / turnout.sum()
        if share < .5:
            proportional = dem + (.5 - share) / (1 - share) * rep
        else:
            proportional = dem - (share - .5) / share * dem
        with np.errstate(divide="ignore", invalid="ignore"):
            odds = np.where(turnout > 0, np.log(dem) - np.log(rep), 0.)
        shift = brentq(lambda x: statewide_share(odds, turnout, x) - .5, -40, 40, xtol=1e-14)
        for swing, adjusted in (("Proportional", proportional), ("Log odds", turnout * expit(odds + shift))):
            if abs(adjusted.sum() / turnout.sum() - .5) > 1e-13:
                raise ValueError("Adjusted votes do not total 50% statewide")
            observed, low, high, whole_low, whole_high, affected = bounds(
                np.stack([adjusted, turnout - adjusted], axis=1),
                codes, district, touches, split_units, cfg["districts"])
            if (np.abs(observed) < 1e-7).any():
                raise ValueError("Numerically unresolved enacted tie")
            for i, (margin, lower, upper, a, b) in enumerate(
                    zip(observed, low, high, whole_low, whole_high), start=1):
                rows.append({"contest": office, "swing": swing, "district": i,
                             "enacted_margin_votes": margin, "lower_bound_margin_votes": lower,
                             "upper_bound_margin_votes": upper,
                             "whole_unit_lower_bound_margin_votes": a,
                             "whole_unit_upper_bound_margin_votes": b})
            states.append({"contest": office, "swing": swing, "enacted_D_seats": int((observed > 0).sum()),
                           "lower_bound_D_seats": int((low > 1e-7).sum()),
                           "upper_bound_D_seats": int((high >= -1e-7).sum()),
                           "whole_unit_lower_bound_D_seats": int((whole_low > 1e-7).sum()),
                           "whole_unit_upper_bound_D_seats": int((whole_high >= -1e-7).sum()),
                           "split_unit_vote_pct": 100 * affected / turnout.sum()})
    args.output.mkdir()
    pd.DataFrame(rows).to_csv(args.output / "split_unit_district_bounds.csv", index=False)
    pd.DataFrame(states).to_csv(args.output / "split_unit_seat_bounds.csv", index=False)
    info = {"split_units": len(split_units), "units": len(keys),
            "districts_touching_split_units": int(touches.loc[touches.unit.isin(split_units), "district"].nunique()),
            "method": "Keep unsplit units fixed. Allow reassignment only among the enacted districts touching "
                      "each split unit, with no balance or contiguity constraint. The arbitrary-vote bounds "
                      "allow each vote to move individually. The whole-unit bounds assign each split unit as a "
                      "single unit. District bounds are independent and seat ranges are conservative.",
            "scorer_sha256": sha(__file__), "prior_replay_sha256": sha(source),
            "output_sha256": {p.name: sha(p) for p in args.output.iterdir()}}
    (args.output / "provenance.json").write_text(json.dumps(info, indent=2) + "\n")


if __name__ == "__main__":
    main()
