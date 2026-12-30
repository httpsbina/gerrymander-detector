"""Plot the seat-gap sensitivity and the Texas enacted district thresholds."""

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd


MODELS = [("proportional", "Proportional", "-"), ("log_odds", "Log odds", "--")]
CONTESTS = {"nc": ("President", "Governor"), "tx": ("President", "US Senate")}
COLORS = ["#225a86", "#aa4e25"]


def label(office):
    return office.replace("US Senate", "U.S. Senate")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if any(args.output.with_suffix(ext).exists() for ext in (".png", ".svg")):
        raise FileExistsError(args.output)
    ranks = pd.read_csv(args.results / "paired_ranks.csv")
    districts = pd.read_csv(args.results / "enacted_district_tipping_points.csv")
    fig = plt.figure(figsize=(11, 7.4), facecolor="white")
    gs = fig.add_gridspec(2, 2, left=.16, right=.965, top=.83, bottom=.12,
                          hspace=.65, wspace=.29, height_ratios=[1.2, 1])
    for i, (state, name) in enumerate((("nc", "North Carolina"), ("tx", "Texas"))):
        ax = fig.add_subplot(gs[0, i])
        ax.axhline(0, color="#738692", lw=1, zorder=0)
        ax.axvline(50, color="#738692", lw=1, ls=":", zorder=0)
        if state == "tx":
            ax.axvspan(53, 54.5, color="#e6edf3", zorder=0)
        for office, color in zip(CONTESTS[state], COLORS):
            rows = ranks[(ranks.state == state) & (ranks.cohort == "Pooled") &
                         (ranks.contest == office)].sort_values("target_share_pct")
            for key, swing, style in MODELS:
                gap = rows[f"enacted_{key}"] - rows[f"median_{key}"]
                ax.plot(rows.target_share_pct, gap, color=color, ls=style,
                        marker="." if state == "tx" else None, lw=2,
                        label=f"{label(office)} · {swing}")
        ax.set_title(name, loc="left", weight="bold", size=12)
        ax.set_xlim(45, 58)
        ax.set_xticks([45, 50, 53, 55, 58])
        ax.xaxis.set_major_formatter(PercentFormatter(100, decimals=0))
        ax.set_ylabel("Enacted seats minus ensemble median" if i == 0 else "")
        ax.legend(loc="upper left", fontsize=8, frameon=False)
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", alpha=.15)
    strip = fig.add_subplot(gs[1, :])
    strip.axvspan(53, 54.5, color="#e6edf3", zorder=0)
    strip.axvline(53, color="#a3b0ba", lw=1, zorder=0)
    strip.axvline(54.5, color="#a3b0ba", lw=1, zorder=0)
    names = []
    for j, (office, color) in enumerate(zip(CONTESTS["tx"], COLORS)):
        rows = districts[(districts.state == "tx") & (districts.contest == office)]
        for k, (key, swing, _) in enumerate(MODELS):
            place = j * 2 + k
            thresholds = rows[f"{key}_tipping_share_pct"].to_numpy()
            count = ((thresholds > 53) & (thresholds <= 54.5)).sum()
            names.append(f"{label(office)} · {swing}")
            ys = np.full(len(rows), place, dtype=float)
            strip.scatter(thresholds, ys, marker="|", s=147, lw=1.25, color=color, alpha=.77)
            strip.text(55.55, place, f"{count} switch", color=color,
                       va="center", ha="right", size=10, weight="bold",
                       bbox={"facecolor": "white", "edgecolor": "none", "alpha": .93, "pad": 2})
    strip.set_yticks(range(4), names)
    strip.tick_params(axis="y", labelsize=9, length=0)
    strip.set_ylim(3.6, -.6)
    strip.set_xlim(52.7, 55.65)
    strip.set_xticks([53, 53.5, 54, 54.5, 55, 55.5])
    strip.xaxis.set_major_formatter(PercentFormatter(100, decimals=1))
    strip.set_title("Texas enacted districts that switch as the statewide vote rises",
                    loc="left", weight="bold", size=12)
    strip.set_xlabel("Statewide Democratic share of the two-party vote")
    strip.spines[["top", "right", "left"]].set_visible(False)
    fig.text(.095, .946, "Do the seat gaps depend on the swing model?", size=20,
             color="#152a42", weight="bold")
    fig.text(.095, .9, "2024 vote patterns · Same saved maps and fixed two-party turnout",
             size=11, color="#435866")
    fig.text(.095, .032, "Each tick in the lower panel marks one enacted district’s 50% crossing. Shading marks the 53%–54.5% interval.",
             size=9, color="#435866")
    fig.savefig(args.output.with_suffix(".png"), dpi=190)
    with matplotlib.rc_context({"svg.hashsalt": "swing-model-comparison"}):
        fig.savefig(args.output.with_suffix(".svg"), metadata={"Date": None})


if __name__ == "__main__":
    main()
