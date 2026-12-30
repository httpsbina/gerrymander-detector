"""Show enacted values against the three passing Texas reference distributions."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from prepare import HERE, PROJECT, sha


def plot(output):
    release = PROJECT / "paired-paper-freeze-20261201/results"
    path = release / "tx/results.json"
    if sha(path) != json.loads((release / "manifest.json").read_text())["output_sha256"]["tx/results.json"]:
        raise ValueError("Frozen source changed")
    frozen = json.loads(path.read_text())["electoral"]
    refs = {}
    for policy, end in (("baseline", 75000), ("compactness", 115000)):
        folder = HERE / f"{policy}_ranks_{end}"
        if sha(folder / "ranks.csv") != json.loads((folder / "provenance.json").read_text())["rank_table_sha256"]:
            raise ValueError("Refined source changed")
        refs[policy] = pd.read_csv(folder / "ranks.csv").query("cohort == 'Pooled'").set_index(["contest","metric","map"])
    fig, axes = plt.subplots(2, 3, figsize=(11, 5.8), sharey=True)
    metrics = {"parity_seats":"Democratic seats at 50%", "majority_tipping_pct":"Vote share for majority (%)",
               "continuous_maximum_1_5":"Largest gain in 1.5 points (seats)"}
    for row, (contest, result) in enumerate(frozen.items()):
        for col, (metric, title) in enumerate(metrics.items()):
            ax = axes[row,col]
            maps = result["cohorts"]["Pooled"][metric]["maps"]
            entries = [maps["PLANC2193"], *(frame.loc[(contest, metric, "PLANC2193")] for frame in refs.values())]
            for j,entry in enumerate(entries):
                ax.plot([entry["q05"], entry["q95"]], [2-j]*2, color="#547782", lw=4, solid_capstyle="round")
                ax.scatter(entry["median"], 2-j, color="#254857", s=27, zorder=3)
            for plan, color, style in (("PLANC2193","#ab6800","--"),("PLANC2333","#913742","-")):
                ax.axvline(maps[plan]["value"], color=color, linestyle=style, lw=1.7, label=plan)
            ax.set_ylim(-.6,2.6)
            ax.spines[["top","right","left"]].set_visible(False)
            ax.set_yticks([2,1,0], ["Original", "Refined baseline", "Compactness"])
            ax.tick_params(axis="y", length=0)
            if row == 0:
                ax.set_title(title, fontsize=10)
            if col == 0:
                ax.set_ylabel(contest, fontweight="bold")
            if row == 1:
                ax.set_xlim(axes[0,col].get_xlim()[0] if col != 1 else min(ax.get_xlim()[0], axes[0,col].get_xlim()[0]),
                            max(ax.get_xlim()[1],axes[0,col].get_xlim()[1]))
                axes[0,col].set_xlim(ax.get_xlim())
    fig.suptitle("Texas enacted plans across three reference ensembles", x=.06, y=.98,
                 ha="left", fontsize=16)
    fig.text(.06,.907,"Points and bars show the median and central 90% of saved maps. Vertical lines show the enacted plans.",fontsize=10)
    handles,_ = axes[0,0].get_legend_handles_labels()
    fig.legend(handles, ["Previous plan (PLANC2193)", "Redraw (PLANC2333)"], loc="lower center", ncol=2, frameon=False)
    fig.subplots_adjust(left=.16,right=.98,top=.78,bottom=.15,wspace=.24,hspace=.42)
    with output.open("xb") as stream:
        fig.savefig(stream, format="png", dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    plot(parser.parse_args().output)
