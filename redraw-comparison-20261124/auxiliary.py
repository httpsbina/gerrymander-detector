"""Audit rare saved draws and visualize paired county sensitivity."""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from historical import count_window
from inputs import HERE, ROOT, checked, sha


def trusted_table(folder, name):
    report = json.loads((HERE / folder / "provenance.json").read_text())
    return pd.read_csv(checked(HERE / folder / name, report["output_sha256"][name]))


def rare_geography():
    manifest = json.loads((ROOT / "deliverables/texas-geographic-freeze-400000/freeze_manifest.json").read_text())
    source = manifest["geographic"]["complete_scores"]
    geo = pd.read_csv(checked(ROOT / source, manifest["checksums"][source]))
    geo = geo[geo.step >= 500]
    ids = trusted_table("log_odds", "rare_draws.csv")
    tips = trusted_table("log_odds", "rare_draw_thresholds.csv")
    fields = ["mean_distance_km", "mean_polsby_popper", "common_cut_edges", "internal_boundary_km"]
    rows = []
    for record in ids.to_dict("records"):
        matching = geo[(geo.seed == record["seed"]) & (geo.step == record["step"])]
        row, = matching.to_dict("records")
        if row["plan_hash"] != record["plan_hash"]:
            raise ValueError("Frozen geography refers to a different assignment")
        thresholds = tips[tips.plan_hash == record["plan_hash"]].sort_values("district")
        gain, start, members = count_window(thresholds.tipping_share_pct.to_numpy() / 100, 1.5)
        rows.append({**record, "continuous_maximum": gain, "continuous_witness_start_pct": start,
                     "districts_in_witness": "|".join(map(str, members)),
                     **{field: row[field] for field in fields},
                     **{f"{field}_percentile": 100 * (geo[field] <= row[field]).mean() for field in fields}})
    return rows


def flow_thresholds():
    tips = trusted_table("historical", "district_tipping_shares.csv")
    result = []
    flows = trusted_table("figures", "texas_focus_additions_by_county.csv")
    for (contest, swing), subset in tips[tips.state == "tx"].groupby(["contest", "swing"]):
        row = {"contest": contest, "swing": swing, "population": int(flows.population.sum())}
        for plan, col, name in [("PLANC2193", "DISTRICT_2023", "earlier"),
                                ("PLANC2333", "DISTRICT_2025", "later")]:
            table = subset[subset["map"] == plan].set_index("district")
            values = flows[col].map(table.tipping_share_pct).to_numpy()
            weights = flows.population.to_numpy()
            center = np.average(values, weights=weights)
            row[f"{name}_weighted_mean_pct"] = center
            row[f"{name}_weighted_sd_pp"] = np.sqrt(np.average((values - center) ** 2, weights=weights))
            row[f"{name}_min_pct"] = values[weights > 0].min()
            row[f"{name}_max_pct"] = values[weights > 0].max()
        result.append(row)
    return result


def plot(table, output):
    fig, axes = plt.subplots(1, 2, figsize=(10.3, 4.85), facecolor="white")
    fig.subplots_adjust(left=.11, right=.965, top=.72, bottom=.23, wspace=.30)
    x = table.scale.to_numpy()
    for ax, title, metrics in zip(axes, ["Democratic seats at 50% statewide", "Largest gain in a 1.5-point window"],
                                  [("old_parity", "new_parity", "median_parity"),
                                   ("old_maximum", "new_maximum", "median_reference_maximum")]):
        for column, label, color in zip(metrics, ["PLANC2193", "PLANC2333", "Ensemble median"],
                                        ["#647782", "#b34d1e", "#267791"]):
            ax.plot(x, table[column], lw=2, marker="o", ms=4, color=color, label=label)
        if ax is axes[1]:
            ax.plot(x, table.largest_reference_maximum, lw=1.1, ls="--", color="#267791",
                    label="Largest saved draw")
        ax.set_xticks(x)
        ax.set_ylim(bottom=0)
        ax.set_title(title, loc="left", size=11, weight="bold")
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", alpha=.18)
        ax.legend(loc="lower left", fontsize=8, frameon=False)
    fig.text(.11, .938, "The Texas redraw under geographically varied swings",
             color="#172c42", size=17, weight="bold")
    fig.text(.11, .86, "Identical county deviations for old, new, and all 31,960 saved maps",
             color="#46616e", size=10)
    fig.supxlabel("Scale of the county differences between 2024 Senate and presidential votes", y=.12, size=10)
    fig.text(.11, .035, "Negative scales reverse the county differences. Zero is the statewide-only log-odds case.",
             color="#46616e", size=8)
    fig.savefig(output / "county_sensitivity.png", dpi=190)
    with matplotlib.rc_context({"svg.hashsalt": "tx-county-sensitivity"}):
        fig.savefig(output / "county_sensitivity.svg", metadata={"Date": None})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    rare, flow = rare_geography(), flow_thresholds()
    table = trusted_table("tx_sensitivity", "scenarios.csv")
    table = table[table.cohort == "Pooled"].sort_values("scale")
    args.output.mkdir()
    pd.DataFrame(rare).to_csv(args.output / "rare_draw_geography.csv", index=False)
    pd.DataFrame(flow).to_csv(args.output / "reassigned_population_threshold_spread.csv", index=False)
    plot(table, args.output)
    (args.output / "provenance.json").write_text(json.dumps({
        "scorer_sha256": sha(__file__),
        "output_sha256": {p.name: sha(p) for p in args.output.iterdir()}
    }, indent=2) + "\n")


if __name__ == "__main__":
    main()
