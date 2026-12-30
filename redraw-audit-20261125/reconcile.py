"""Check matching gain definitions and quantify the majority crossing."""

import argparse
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]
REDRAW = PROJECT / "redraw-comparison-20261124"
SCAN = PROJECT / "seat-gain-window-20261124"
MAPS = {"tx": ("PLANC2193", "PLANC2333"), "nc": ("C2023E", "C2025E")}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(folder, name):
    receipt = json.loads((folder / "provenance.json").read_text())
    path = folder / name
    if sha(path) != receipt["output_sha256"][name]:
        raise ValueError(f"Checksum differs: {path}")
    return pd.read_csv(path, dtype={"cohort": str})


def plot(majority, tips, output):
    fig, ax = plt.subplots(figsize=(11, 5.8), facecolor="white")
    fig.subplots_adjust(left=.22, right=.95, top=.76, bottom=.17)
    tx = majority[majority.state == "tx"].sort_values(["contest", "swing"])
    for i, row in enumerate(tx.itertuples()):
        shown = [tips[(tips.state == "tx") & (tips.contest == row.contest) &
                      (tips.swing == row.swing) & (tips["map"] == plan)]
                 for plan in MAPS["tx"]]
        for offset, part, color in [(.13, shown[0], "#516878"), (-.13, shown[1], "#a94c25")]:
            ax.scatter(part.tipping_share_pct, np.full(len(part), i + offset),
                       marker="|", s=63, color=color, alpha=.57)
        ax.plot([row.previous_majority_pct, row.new_majority_pct], [i+.13, i-.13],
                color="#1b2b37", lw=1.1, zorder=2)
        ax.scatter([row.previous_majority_pct, row.new_majority_pct], [i+.13,i-.13],
                   color=["#516878", "#a94c25"], s=54, zorder=3, edgecolor="white")
        ax.text(55.93, i, f"{row.threshold_change_pp:+.2f} pp", fontsize=10, ha="right", va="center")
    ax.set_yticks(range(len(tx)), [f"{r.contest.replace('US Senate','U.S. Senate')} · "
                                   f"{r.swing.replace('_',' ')}" for r in tx.itertuples()])
    ax.invert_yaxis()
    ax.set_xlim(51.8,56.05)
    ax.set_xticks([52,53,54,55,56], ["52%","53%","54%","55%","56%"])
    ax.set_xlabel("Modeled statewide Democratic two-party vote share", labelpad=9)
    ax.grid(axis="x", alpha=.2)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(axis="y", length=0)
    fig.text(.08,.942,"Texas’s 20th seat moved slightly earlier",weight="bold",size=20,color="#163047")
    fig.text(.08,.884,"The redraw reduced Democratic seats at parity and moved the majority threshold down.",
             size=11,color="#486270")
    fig.text(.08,.82,"PLANC2193",color="#516878",weight="bold")
    fig.text(.197,.82,"PLANC2333",color="#a94c25",weight="bold")
    fig.text(.08,.04,"Ticks show tipping shares within the plotted range. The large dots mark the strict 20-seat majority threshold.",
             size=9,color="#486270")
    fig.savefig(output / "texas_majority_threshold.png",dpi=180)
    fig.savefig(output / "texas_majority_threshold.svg",metadata={"Date": None})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    enacted = read(REDRAW / "historical", "map_summary.csv")
    curves = read(REDRAW / "historical", "map_curves.csv")
    tips = read(REDRAW / "historical", "district_tipping_shares.csv")
    gains, majorities, checks = [], [], 0
    for swing in ("proportional", "log_odds"):
        references = read(REDRAW / swing, "reference_draws.csv")
        earlier = read(SCAN / swing, "scan_summary.csv")
        earlier = earlier[earlier.kind == "Each plan's maximum"]
        for (state, contest), pooled in references.groupby(["state", "contest"]):
            old, new = MAPS[state]
            source = enacted[(enacted.state == state) & (enacted.contest == contest) &
                             (enacted.swing == swing)]
            chain_groups = [("Pooled", pooled), *pooled.groupby("cohort")]
            for width in (1., 1.5, 2.):
                k = f"{width:g}".replace(".", "_")
                old_row = source[(source["map"] == old) & (source.width_pp == width)].iloc[0]
                new_row = source[(source["map"] == new) & (source.width_pp == width)].iloc[0]
                for cohort, sample in chain_groups:
                    archived, = earlier[(earlier.state == state) & (earlier.contest == contest) &
                                         (earlier.cohort == cohort) & (earlier.width_pp == width)].to_dict("records")
                    values = sample[f"grid_maximum_{k}"].to_numpy()
                    if (len(values), new_row.grid_gain, np.median(values), values.max(),
                            (values >= new_row.grid_gain).sum(), "|".join(map(str,np.bincount(values)))) != (
                            archived["draws"], archived["enacted_gain"], archived["reference_median"],
                            archived["reference_max"], archived["at_least_enacted"], archived["gain_histogram"]):
                        raise ValueError("Prior grid comparison does not reproduce")
                    checks += 1
                    for method in ("grid", "continuous"):
                        field = f"{method}_maximum_{k}"
                        y = sample[field].to_numpy() if field in sample else None
                        gain = int(new_row[f"{method}_gain"])
                        if method == "continuous" and y is not None and (y < values).any():
                            raise ValueError("Continuous maximum below grid maximum")
                        gains.append(dict(state=state, contest=contest, swing=swing, cohort=cohort,
                                          width_pp=width, method=method, previous_gain=old_row[f"{method}_gain"],
                                          new_gain=gain, reference_draws=None if y is None else len(y),
                                          reference_median=None if y is None else np.median(y),
                                          reference_max=None if y is None else y.max(),
                                          matches_or_exceeds=None if y is None else (y >= gain).sum()))
            majority_s = source[source.width_pp == 1.5].set_index("map")
            a, b = majority_s.loc[old], majority_s.loc[new]
            majority = 20 if state == "tx" else 8
            grid = curves[(curves.state == state) & (curves.contest == contest) & (curves.swing == swing)]
            grid_a, grid_b = [grid.loc[(grid["map"] == plan) & (grid.D_seats >= majority),
                                     "target_share_pct"].min() for plan in (old,new)]
            ar, br = a.majority_tipping_share_pct, b.majority_tipping_share_pct
            x = pooled.majority_grid_first_win_pct
            y = pooled.get("majority_tipping_pct")
            majorities.append(dict(state=state, contest=contest, swing=swing, previous_parity=a.parity_seats,
                                   new_parity=b.parity_seats, previous_majority_pct=ar,new_majority_pct=br,
                                   threshold_change_pp=br-ar, previous_grid_first_win=grid_a,
                                   new_grid_first_win=grid_b, reference_grid_first_win_median=x.median(),
                                   reference_continuous_threshold_median=None if y is None else y.median(),
                                   threshold_gap_vs_continuous_reference=None if y is None else br-y.median()))
    if checks != 72:
        raise ValueError(f"Expected 72 matched archived grid rows, verified {checks}")
    args.output.mkdir()
    pd.DataFrame(gains).to_csv(args.output / "maximum_gain_versions.csv",index=False)
    frame = pd.DataFrame(majorities)
    frame.to_csv(args.output / "majority_thresholds.csv",index=False)
    plot(frame,tips,args.output)
    (args.output / "verification.json").write_text(json.dumps({
        "verified_prior_grid_rows": checks,
        "log_odds_continuous_reference": "Unavailable. Continuous historical and enacted values have no ensemble rank.",
        "summary_sha256": {p.name:sha(p) for p in sorted(args.output.iterdir())},
    },indent=2)+"\n")


if __name__ == "__main__":
    main()
