"""Score both enacted maps and measure their population overlap."""

import argparse
from fractions import Fraction
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from inputs import HERE, NAMES, STATES, TX_OLD_SHA, blocks, sha, sources
from scan import GRID
from robustness import statewide_share

WIDTHS = (1., 1.5, 2.)
FOCUS = [2, 3, 5, 6, 21, 22, 27, 31]


def proportional_tips(dem, rep, total_d, total_r):
    share = total_d / (total_d + total_r)
    dem, rep = np.asarray(dem), np.asarray(rep)
    return np.where(dem >= rep, share * (dem + rep) / (2 * np.maximum(dem, 1)),
                    1 - (1 - share) * (dem + rep) / (2 * np.maximum(rep, 1)))


def rational_tips(dem, rep, total_d, total_r):
    share = Fraction(int(total_d), int(total_d + total_r))
    return [share * Fraction(int(d + r), int(2 * d)) if d >= r else
            1 - (1 - share) * Fraction(int(d + r), int(2 * r)) for d, r in zip(dem, rep)]


def count_window(tips, width):
    """Return max and one valid interval using [start, end) threshold inclusion."""
    exact = isinstance(tips[0], Fraction)
    lo, hi = (Fraction(2, 5), Fraction(3, 5)) if exact else (.4, .6)
    length = Fraction(str(width)) / 100 if exact else width / 100
    ordered = sorted((tip, i) for i, tip in enumerate(tips, start=1) if lo <= tip < hi)
    largest, winning_start, members = 0, lo, []
    for first, _ in ordered:
        start = min(first, hi - length)
        group = [i for tip, i in ordered if start <= tip < start + length]
        if len(group) > largest:
            largest, winning_start, members = len(group), start, group
    return largest, float(winning_start) * 100, members


def log_odds_tips(dem, rep, assignment, size):
    turnout = (dem + rep).astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        odds = np.where(turnout > 0, np.log(dem) - np.log(rep), 0.)
    tips = []
    for district in range(1, size + 1):
        inside = assignment == district
        u, t = odds[inside], turnout[inside]
        shift = brentq(lambda x: statewide_share(u, t, x) - .5, -40, 40, xtol=1e-12)
        if abs(statewide_share(u, t, shift) - .5) > 2e-13:
            raise ValueError("District root failed")
        tips.append(statewide_share(odds, turnout, shift))
    return tips


def overlap(frame, state):
    moved = frame.DISTRICT_2023 != frame.DISTRICT_2025
    flows = (frame.groupby(["DISTRICT_2023", "DISTRICT_2025"], as_index=False)
             .agg(blocks=("GEOID20", "size"), population=("TOTPOP", "sum")))
    flows.insert(0, "state", state)
    touched = frame[["UNIT", "DISTRICT_2023", "DISTRICT_2025"]].drop_duplicates()
    earlier = touched.groupby("UNIT").DISTRICT_2023.nunique()
    later = touched.groupby("UNIT").DISTRICT_2025.nunique()
    inventory = {
        "blocks": len(frame), "population": int(frame.TOTPOP.sum()),
        "population_with_different_numbered_district": int(frame.loc[moved, "TOTPOP"].sum()),
        "units": int(frame.UNIT.nunique()), "old_split_units": int((earlier > 1).sum()),
        "new_split_units": int((later > 1).sum()), "either_split_units": int(((earlier > 1) | (later > 1)).sum()),
        "nonempty_unit_old_new_assignment_pieces": len(touched),
    }
    return flows, inventory


def describe(state, cfg, frame, votes, models):
    summaries, scores, districts = [], [], []
    for label, column in zip(NAMES[state], ["DISTRICT_2023", "DISTRICT_2025"]):
        assignment = frame[column].to_numpy(dtype=int)
        for i, model in enumerate(models):
            office = model["office"]
            dem, rep = votes[:, i, :].T
            d = np.bincount(assignment, weights=dem)[1:].astype(np.int64)
            r = np.bincount(assignment, weights=rep)[1:].astype(np.int64)
            if (d + r <= 0).any():
                raise ValueError("Empty enacted districts")
            for swing, tips in [
                ("proportional", rational_tips(d, r, dem.sum(), rep.sum())),
                ("log_odds", log_odds_tips(dem, rep, assignment, cfg["districts"])),
            ]:
                base = {"state": state, "contest": office, "swing": swing, "map": label}
                values = np.array(tips, dtype=float)
                if swing == "proportional":
                    curve = np.array([sum(t < Fraction(round(x * 2), 200) for t in tips) for x in GRID])
                else:
                    if np.min(np.abs(values[:, None] - GRID[None, :] / 100)) <= 1e-12:
                        raise ValueError("Unresolved enacted tie at grid share")
                    curve = (values[:, None] < GRID[None, :] / 100).sum(axis=0)
                for district, t in enumerate(values, start=1):
                    districts.append({**base, "district": district, "tipping_share_pct": t * 100})
                for x, y in zip(GRID, curve):
                    scores.append({**base, "target_share_pct": x, "D_seats": y})
                for w in WIDTHS:
                    largest, start, members = count_window(tips, w)
                    lag = int(w * 2)
                    gains = curve[lag:] - curve[:-lag]
                    summaries.append({**base, "width_pp": w, "parity_seats": int(curve[20]),
                                      "majority_tipping_share_pct": 100 * sorted(values)[len(values) // 2],
                                      "continuous_gain": largest, "continuous_witness_start_pct": start,
                                      "continuous_witness_districts": "|".join(map(str, members)),
                                      "grid_gain": int(gains.max()),
                                      "grid_max_starts_pct": "|".join(map(str, GRID[:-lag][gains == gains.max()]))})
    return summaries, scores, districts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    summaries, curves, thresholds, overlaps = [], [], [], []
    inventory = {}
    for state, cfg in STATES.items():
        _, _, hashes, models = sources(state)
        frame, votes = blocks(state, hashes, models)
        results, scores, tips = describe(state, cfg, frame, votes, models)
        summaries.extend(results)
        curves.extend(scores)
        thresholds.extend(tips)
        flows, inventory[state] = overlap(frame, state)
        overlaps.append(flows)
        if state == "tx":
            columns = [column for m in models for column in m["columns"]]
            focus = frame[frame.DISTRICT_2025.isin(FOCUS)]
            changed = (focus.groupby(["DISTRICT_2025", "DISTRICT_2023", "COUNTY_FIPS"], as_index=False)
                       .agg(blocks=("GEOID20", "size"), population=("TOTPOP", "sum"),
                            **{c: (c, "sum") for c in columns}))
    args.output.mkdir()
    for name, frame in [
        ("map_summary", pd.DataFrame(summaries)), ("map_curves", pd.DataFrame(curves)),
        ("district_tipping_shares", pd.DataFrame(thresholds)), ("district_overlap", pd.concat(overlaps)),
        ("texas_focus_district_flows", changed),
    ]:
        frame.to_csv(args.output / f"{name}.csv", index=False)
    report = {"graph_overlay_preflight": inventory, "historical_texas_map_sha256": TX_OLD_SHA,
              "plan_sha256": sha(HERE / "ANALYSIS_PLAN.md"), "scorer_sha256": sha(__file__),
              "inputs_reader_sha256": sha(HERE / "inputs.py"),
              "output_sha256": {p.name: sha(p) for p in sorted(args.output.iterdir())}}
    (args.output / "provenance.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
