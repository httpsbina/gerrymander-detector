"""Plot Texas's largest 1.5-point seat gains for each swing and contest."""

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    root = args.folder
    paths = [root / f"texas_window_scan.{ext}" for ext in ("png", "svg")]
    if any(p.exists() for p in paths):
        raise FileExistsError(paths[0])
    frames = [pd.read_csv(root / swing / "scan_summary.csv") for swing in ("proportional", "log_odds")]
    fig, axes = plt.subplots(2, 2, figsize=(10, 7.1), sharex=True, sharey=True, facecolor="white")
    fig.subplots_adjust(left=.115, right=.96, top=.79, bottom=.13, hspace=.53, wspace=.24)
    max_value = 0
    for i, (frame, swing) in enumerate(zip(frames, ("Proportional", "Log odds"))):
        selected = frame[(frame.state == "tx") & (frame.cohort == "Pooled") &
                         (frame.kind == "Each plan's maximum") & (frame.width_pp == 1.5)]
        for j, (office, title) in enumerate((("President", "President"), ("US Senate", "U.S. Senate"))):
            ax = axes[i, j]
            row, = selected[selected.contest == office].to_dict("records")
            counts = np.asarray(row["gain_histogram"].split("|"), dtype=int)
            max_value = max(max_value, row["enacted_gain"], row["reference_max"])
            ax.bar(np.arange(counts.size), 100 * counts / row["draws"],
                   width=.83, color="#367198", zorder=2)
            ax.axvline(row["enacted_gain"], color="#ae4e28", lw=2.1, zorder=3)
            ax.text(.97, .93, f"Enacted +{row['enacted_gain']} seats", transform=ax.transAxes,
                    ha="right", va="top", size=9, color="#a04523", weight="bold",
                    bbox={"facecolor": "white", "alpha": .94, "edgecolor": "none", "pad": 2})
            count = row["at_least_enacted"]
            tail = "1 saved draw matched" if count == 1 else f"{count:,} saved draws met or exceeded it"
            ax.text(.97, .81, tail,
                    transform=ax.transAxes, ha="right", va="top", size=8, color="#49606f",
                    bbox={"facecolor": "white", "alpha": .94, "edgecolor": "none", "pad": 2})
            ax.set_title(f"{title} · {swing}", loc="left", weight="bold", size=11)
            ax.yaxis.set_major_formatter(PercentFormatter(100))
            ax.grid(axis="y", alpha=.19)
            ax.spines[["top", "right"]].set_visible(False)
            if j == 0:
                ax.set_ylabel("Saved plans")
    axes[0, 0].set_xlim(-.5, max_value + .9)
    axes[0, 0].set_xticks(range(0, max_value + 1, 2))
    fig.supxlabel("Largest Democratic seat gain in any 1.5-point statewide swing", y=.05, size=11)
    fig.text(.115, .948, "How often do Texas maps gain seats this fast?", color="#142b40",
             size=19, weight="bold")
    fig.text(.115, .897, "Each of 31,960 saved plans is evaluated in its own steepest window.",
             color="#49606f", size=11)
    fig.text(.115, .863, "2024 votes · Window endpoints on the 40%–60% statewide vote-share grid",
             color="#49606f", size=10)
    fig.savefig(paths[0], dpi=190)
    with matplotlib.rc_context({"svg.hashsalt": "texas-seat-gain-scan"}):
        fig.savefig(paths[1], metadata={"Date": None})


if __name__ == "__main__":
    main()
