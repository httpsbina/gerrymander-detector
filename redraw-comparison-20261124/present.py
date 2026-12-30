"""Export publication tables, district population attributions, and comparison figures."""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment

from inputs import HERE, NAMES, checked, sha

COUNTY_SHA = "9f6e5f6eb6ac2f5e9a36d5fd01dec77991bddc75118f748a069441a4782970d6"


def figures(historical, reference, axes, state, contest):
    old, new = NAMES[state]
    colors = ["#526873", "#b04b21"]
    subset = historical[(historical.state == state) & (historical.contest == contest) &
                        (historical.swing == "proportional")]
    ref = reference[(reference.state == state) & (reference.contest == contest)]
    envelope = ref.groupby("ordered_district").agg(q05=("q05", "min"), q95=("q95", "max"))
    order = envelope.index.to_numpy()
    axes.fill_between(order, envelope.q05.to_numpy(), envelope.q95.to_numpy(), color="#dae7ed",
                      label="Cohort 5th–95th percentile envelope")
    for index, (_, group) in enumerate(ref.groupby("cohort")):
        axes.plot(group.ordered_district, group["median"], color="#278096", lw=1.2,
                  label="Ensemble cohort medians" if index == 0 else None)
    for plan, color in zip((old, new), colors):
        values = np.sort(subset.loc[subset["map"] == plan, "tipping_share_pct"])
        axes.plot(order, values, marker=".", ms=4, lw=1.8, color=color, label=plan)
    axes.axhline(50, color="#637785", lw=.9, ls=":")
    axes.set_title(f"{'Texas' if state == 'tx' else 'North Carolina'} · {contest.replace('US Senate', 'U.S. Senate')}",
                   weight="bold", loc="left", size=11)
    axes.set_xlim(1, len(order))
    axes.yaxis.set_major_formatter(PercentFormatter(100, decimals=0))
    axes.grid(axis="y", alpha=.18)
    axes.spines[["right", "top"]].set_visible(False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    initial = pd.read_csv(HERE / "historical/map_summary.csv")
    shapes = pd.read_csv(HERE / "historical/district_tipping_shares.csv")
    figures_input = pd.read_csv(HERE / "proportional/reference_ordered_thresholds.csv")
    flows = pd.read_csv(HERE / "historical/texas_focus_district_flows.csv", dtype={"COUNTY_FIPS": str})
    counties = pd.read_csv(checked(HERE / "inputs/national_county2020.txt", COUNTY_SHA), sep="|", dtype=str)
    names = counties.assign(COUNTY_FIPS=counties.STATEFP + counties.COUNTYFP)[["COUNTY_FIPS", "COUNTYNAME"]]
    flows = flows.merge(names, on="COUNTY_FIPS", validate="many_to_one")
    overlaps = pd.read_csv(HERE / "historical/district_overlap.csv")
    matches = []
    focus = []
    for state, old_new in overlaps.groupby("state"):
        matrix = old_new.pivot(index="DISTRICT_2023", columns="DISTRICT_2025", values="population").fillna(0)
        rows, cols = linear_sum_assignment(matrix.to_numpy(), maximize=True)
        for i, j in zip(rows, cols):
            old, new = matrix.index[i], matrix.columns[j]
            common = int(matrix.iloc[i, j])
            total = int(matrix.iloc[:, j].sum())
            matches.append({"state": state, "old": old, "new": new, "common_population": common,
                            "new_district_population": total, "same_area_pct": 100 * common / total})
            if state != "tx" or new not in set(flows.DISTRICT_2025):
                continue
            added = flows[(flows.DISTRICT_2025 == new) & (flows.DISTRICT_2023 != old)].copy()
            if added.population.sum() != total - common:
                raise ValueError("Unaccounted reassigned population")
            for row in added.sort_values("population", ascending=False).to_dict("records"):
                focus.append({"matched_old_district": old, **row})
    args.output.mkdir()
    pd.DataFrame(matches).to_csv(args.output / "population_overlap_matches.csv", index=False)
    pd.DataFrame(focus).to_csv(args.output / "texas_focus_additions_by_county.csv", index=False)
    scans = pd.concat([pd.read_csv(HERE / swing / "reference_diagnostics.csv") for swing in ("proportional", "log_odds")])
    scans = scans[(scans.cohort == "Pooled") & (scans.scope == "Cohort")]
    rows = []
    for (state, race, swing), data in initial[initial.width_pp == 1.5].groupby(["state", "contest", "swing"]):
        prev, new = [data[data["map"] == name].iloc[0] for name in NAMES[state]]
        prev_rows = scans[(scans.state == state) & (scans.contest == race) & (scans.swing == swing)].set_index("quantity")
        for quantity, row_key, ref_key in [
            ("Seats at parity", "parity_seats", "parity_seats"),
            ("Majority tipping share", "majority_tipping_share_pct",
             "majority_tipping_pct" if swing == "proportional" else "majority_grid_first_win_pct"),
            ("Maximum gain on the half-point grid", "grid_gain", "grid_maximum_1_5"),
            ("Earliest steepest grid window start", "grid_max_starts_pct", "grid_window_start_1_5_pct"),
            ("Maximum gain in a continuous window", "continuous_gain",
             "continuous_maximum_1_5" if swing == "proportional" else None),
        ]:
            row = {"state": state, "contest": race, "swing": swing, "quantity": quantity,
                   "old_map_value": str(prev[row_key]).split("|")[0], "new_map_value": str(new[row_key]).split("|")[0]}
            if ref_key:
                agg = prev_rows.loc[ref_key]
                row.update({"reference_statistic": ref_key, "reference_q05": agg.q05,
                            "reference_median": agg["median"], "reference_q95": agg.q95,
                            "reference_censored": agg.above_grid_censored})
            rows.append(row)
    pd.DataFrame(rows).to_csv(args.output / "old_new_reference_table.csv", index=False)
    fig, axes = plt.subplots(2, 2, figsize=(10.6, 7.8), facecolor="white")
    fig.subplots_adjust(left=.12, bottom=.1, top=.81, right=.96, hspace=.45, wspace=.28)
    for (state, contest), ax in zip(
        [("tx", "President"), ("tx", "US Senate"), ("nc", "President"), ("nc", "Governor")], axes.flat
    ):
        figures(shapes, figures_input, ax, state, contest)
        ax.legend(loc="upper left", fontsize=8, frameon=False)
    fig.text(.12, .947, "What the redraw changed in Texas and North Carolina",
             size=18, color="#162f43", weight="bold")
    fig.text(.12, .898, "Districts ordered by the statewide share where their modeled vote crosses 50%.",
             size=10, color="#486271")
    fig.text(.12, .86, "2024 votes · Proportional swing · Identical vote inputs for both maps and the ensemble",
             size=9, color="#486271")
    fig.supxlabel("District order by tipping share", y=.035, size=11)
    fig.supylabel("Democratic statewide share at the district tipping point", x=.023, size=11)
    fig.savefig(args.output / "ordered_tipping_shares.png", dpi=190)
    with matplotlib.rc_context({"svg.hashsalt": "redraw-ordered-thresholds"}):
        fig.savefig(args.output / "ordered_tipping_shares.svg", metadata={"Date": None})
    (args.output / "provenance.json").write_text(json.dumps({
        "scorer_sha256": sha(__file__), "county_reference_sha256": COUNTY_SHA,
        "output_sha256": {p.name: sha(p) for p in sorted(args.output.iterdir())}
    }, indent=2) + "\n")


if __name__ == "__main__":
    main()
