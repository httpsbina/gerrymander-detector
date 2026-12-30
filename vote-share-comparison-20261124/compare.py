"""Compare congressional seat counts at common two-party statewide vote shares."""

import argparse
from collections import Counter
import json
from pathlib import Path
import pickle
import sys
from zipfile import ZipFile

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator, PercentFormatter
import numpy as np
import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "httpsbina/gerrymander-detector"
sys.path.insert(0, str(ROOT))
from paper.score_checkpoint_elections import load_votes, sha


CAMPAIGN = Path("outputs/analysis/geographic_continuation_20261118")
STATES = {
    "nc": {
        "name": "North Carolina", "steps": 45_000, "districts": 14, "map": "C2025E",
        "milestone": "nc_045000", "cohort": "start",
        "groups": {"2023": "nc_block_union_2023", "2025": "nc_block_union_2025"},
        "headlines": ("President", "Governor"),
        "scores_sha": "d6f2e9733be7edad2d9822acc6d0ec02f3e9c55875f02e905715037fb8bfbaae",
        "report_sha": "091511a35c5ddfb2250d4a27376e40ea2518dabd5a435ddbcaed8a9dff43d9e7",
    },
    "tx": {
        "name": "Texas", "steps": 400_000, "districts": 38, "map": "PLANC2333",
        "milestone": "tx_400000", "cohort": "cohort",
        "groups": {"Baseline": "tx_rebuild", "Dispersed": "tx_dispersed"},
        "headlines": ("President", "US Senate"),
        "scores_sha": "ac403d93d78c9ded3df2783c3ef4b427c88d8db73a9562ad047b2e7a2db4f1fa",
        "report_sha": "bb4d8e7ad4109467c20723e4dcda6523e6ee289d95cb622b4d62e98c773ee63d",
    },
}
DENOMINATOR = 200
TARGETS = range(80, 121)
COLORS = ("#225a86", "#aa4e25")


def checked(path, expected):
    if sha(path) != expected:
        raise ValueError(f"Input checksum differs: {path}")
    return path


def enacted_votes(master, archive, state, models, districts):
    columns = [column for model in models for column in model["columns"]]
    mapping = pd.read_csv(master, usecols=["GEOID20", "DISTRICT_2025"],
                          dtype={"GEOID20": str})
    with ZipFile(archive) as source, source.open(f"{state}_2024_gen_2020_blocks.csv") as stream:
        votes = pd.read_csv(stream, usecols=["GEOID20", *columns], dtype={"GEOID20": str})
    joined = mapping.merge(votes, on="GEOID20", validate="one_to_one")
    if len(joined) != len(mapping) or len(joined) != len(votes):
        raise ValueError("Incomplete enacted block assignment")
    totals = joined.groupby("DISTRICT_2025")[columns].sum()
    if totals.index.tolist() != list(range(1, districts + 1)):
        raise ValueError("Enacted district coverage differs")
    return totals.to_numpy(dtype=np.int64).reshape(districts, len(models), 2)


def read_state(state, cfg):
    previous = PROJECT / f"{state}-election-comparison-20261124/replay"
    report = json.loads(checked(previous / "results.json", cfg["report_sha"]).read_text())
    reference = pd.read_csv(checked(previous / "checkpoint_scores.csv", cfg["scores_sha"]),
                            dtype={cfg["cohort"]: str})
    hashes = report["inputs_sha256" if state == "nc" else "input_sha256"]
    manifest_path = CAMPAIGN / f"production/{cfg['milestone']}/primary/snapshot/manifest.json"
    manifest = json.loads(checked(ROOT / manifest_path, hashes[str(manifest_path)]).read_text())
    assembled = []
    all_models = None
    for cohort, group in cfg["groups"].items():
        spec = manifest["experiments"][group]
        if (spec["steps"], spec["warmup"], spec["districts"]) != (cfg["steps"], 500, cfg["districts"]):
            raise ValueError("Unexpected snapshot scope")
        dataset = checked(ROOT / spec["dataset"], hashes[spec["dataset"]])
        vote_hashes = {}
        unit, models, enacted_counts, _ = load_votes(ROOT, state, dataset, vote_hashes)
        if any(hashes.get(path) != digest for path, digest in vote_hashes.items()):
            raise ValueError("Vote input differs from original replay")
        selected = [i for i, model in enumerate(models)
                    if state == "tx" or model["office"] in cfg["headlines"]]
        models = [models[i] for i in selected]
        unit = unit[:, selected, :].astype(np.int64)
        statewide = unit.sum(axis=0)
        if all_models is None:
            master = next(ROOT / path for path in vote_hashes if path.endswith("blocks_master.csv"))
            archive = next(ROOT / path for path in vote_hashes if path.endswith("_blocks_csv.zip"))
            enacted = enacted_votes(master, archive, state, models, cfg["districts"])
            all_models = models
        if (models != all_models or not np.array_equal(enacted.sum(axis=0), statewide)
                or (enacted.sum(axis=2) <= 0).any()
                or (enacted[:, :, 0] > enacted[:, :, 1]).sum(axis=0).tolist()
                != [enacted_counts["2025"][i] for i in selected]):
            raise ValueError("Enacted vote totals do not reproduce the original replay")
        transition, = spec["platform_transitions"]
        receipt = json.loads(checked(ROOT / transition["path"], transition["sha256"]).read_text())
        switches = {c["seed"]: c["first_new_segment_step"] for c in receipt["chains"]}
        group_rows = reference[reference[cfg["cohort"]] == cohort]
        tag = f"{spec['epsilon']:g}".replace(".", "p")
        group_totals = []
        weights = unit.reshape(len(unit), -1)
        for seed in spec["seeds"]:
            rows = group_rows[group_rows.seed == seed].sort_values("step")
            expected_steps = np.arange(599, spec["steps"], 100)
            if not np.array_equal(rows.step.to_numpy(), expected_steps):
                raise ValueError(f"Missing checkpoint scores for {state} seed {seed}")
            print(f"{state.upper()} {cohort} seed {seed}", flush=True)
            seed_totals = []
            for row in rows.to_dict(orient="records"):
                boundary = row["step"] + 1
                location = (CAMPAIGN / "source_histories" / group if boundary < switches[seed]
                            else CAMPAIGN / "verification" / group / "native_boundary")
                filename = f"{spec['prefix']}_checkpoint_eps{tag}_seed{seed}_next{boundary}.pkl"
                path = location / "checkpoints" / filename
                with checked(ROOT / path, hashes[str(path)]).open("rb") as stream:
                    checkpoint = pickle.load(stream)
                if (checkpoint["plan_hash"], checkpoint["seed"], checkpoint["next_step"]) != (
                        row["plan_hash"], seed, boundary):
                    raise ValueError(f"Checkpoint identity differs: {path}")
                labels = np.fromiter((checkpoint["assignment"][i] for i in range(len(unit))),
                                     dtype=np.intp, count=len(unit))
                totals = np.stack([
                    np.bincount(labels, weights=column, minlength=spec["districts"] + 1)[1:]
                    for column in weights.T], axis=1).astype(np.int64).reshape(
                        spec["districts"], len(models), 2)
                if not np.array_equal(totals.sum(axis=0), statewide) or (totals.sum(axis=2) <= 0).any():
                    raise ValueError(f"District vote coverage differs: {path}")
                if ((totals[:, :, 0] > totals[:, :, 1]).sum(axis=0).tolist()
                        != [row[model["office"]] for model in models]):
                    raise ValueError(f"Observed vote score differs: {path}")
                seed_totals.append(totals)
            group_totals.extend(seed_totals)
        assembled.append((cohort, np.stack(group_totals)))
    if sum(len(totals) for _, totals in assembled) != len(reference):
        raise ValueError("Unexpected saved assignment count")
    return all_models, enacted, assembled


def shifted_seats(votes, statewide, target, denominator):
    """Use exact integer comparisons after proportional switching between parties."""
    d, r = map(int, statewide)
    delta = target * (d + r) - denominator * d
    dem, rep = votes[..., 0], votes[..., 1]
    if delta >= 0:
        return ((dem - rep) * (denominator * r) + (2 * delta) * rep > 0).sum(axis=-1)
    return ((dem - rep) * (denominator * d) + (2 * delta) * dem > 0).sum(axis=-1)


def compare_votes(state, cfg, models, enacted, groups):
    result = []
    for i, model in enumerate(models):
        office = model["office"]
        reference = enacted[:, i, :]
        total = reference.sum(axis=0)
        d, r = map(int, total)
        for target in TARGETS:
            seat_count = int(shifted_seats(reference, total, target, DENOMINATOR))
            by_cohort = [(label, shifted_seats(votes[:, :, i, :], total, target, DENOMINATOR))
                         for label, votes in groups]
            for cohort, sample in [("Pooled", np.concatenate([v for _, v in by_cohort])), *by_cohort]:
                q05, median, q95 = np.quantile(sample, [0.05, 0.5, 0.95], method="inverted_cdf")
                below, tied, above = [int(mask.sum()) for mask in
                                      (sample < seat_count, sample == seat_count, sample > seat_count)]
                result.append({
                    "state": state, "contest": office, "cohort": cohort,
                    "original_vote_share_pct": 100 * d / (d + r),
                    "target_share_pct": 100 * target / DENOMINATOR,
                    "enacted": seat_count, "median": int(median), "q05": int(q05), "q95": int(q95),
                    "below": below, "tied": tied, "above": above, "draws": sample.size,
                    "at_or_below_pct": 100 * (below + tied) / sample.size,
                    "histogram": "|".join(map(str, np.bincount(sample, minlength=cfg["districts"] + 1))),
                })
    return result


def plot(state, cfg, frame, output):
    pooled = frame[(frame.state == state) & (frame.cohort == "Pooled")]
    fig = plt.figure(figsize=(11, 7.4), facecolor="white")
    gs = fig.add_gridspec(2, 2, left=.095, right=.96, bottom=.13, top=.82, hspace=.67, wspace=.24)
    axes = [fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1])]
    rank = fig.add_subplot(gs[1, :])
    fig.text(.095, .944, f"{cfg['name']} · Partisan seats at equal statewide vote shares",
             size=19, weight="bold", color="#142835")
    fig.text(.095, .898,
             f"Enacted plan {cfg['map']} versus {pooled.draws.iloc[0]:,} saved plans · 2024 vote patterns",
             size=11, color="#435866")
    rank.axhspan(0, 5, color="#e8eef3", zorder=0, label="Lowest 5%")
    if state == "tx":
        other = pooled[~pooled.contest.isin(cfg["headlines"])]
        bounds = other.groupby("target_share_pct").at_or_below_pct.agg(["min", "max"])
        rank.fill_between(bounds.index.to_numpy(float), bounds["min"].to_numpy(float),
                          bounds["max"].to_numpy(float), color="#babfc7", alpha=.4,
                          label="Range across 7 other contests", step="mid")
    for i, (ax, color, office) in enumerate(zip(axes, COLORS, cfg["headlines"])):
        data = pooled[pooled.contest == office]
        x = data.target_share_pct.to_numpy(float)
        ax.fill_between(x, data.q05, data.q95, color="#cad8e2", alpha=.77,
                        step="mid", label="Ensemble middle 90%")
        ax.step(x, data["median"], where="mid", color="#546874", ls="--", lw=1.8,
                label="Ensemble median")
        ax.step(x, data.enacted, where="mid", color=color, lw=2.4, label="Enacted map")
        office_label = office.replace("US Senate", "U.S. Senate")
        observed = data.original_vote_share_pct.iloc[0]
        ax.set_title(f"{office_label}  ·  observed share {observed:.1f}%", loc="left",
                     size=11, weight="bold")
        ax.set_ylim(-.5, cfg["districts"] + .5)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=6, integer=True))
        ax.set_ylabel("Democratic seats" if i == 0 else None)
        ax.legend(loc="upper left", fontsize=8, frameon=False)
        rank.step(x, data.at_or_below_pct, where="mid", color=color, lw=2.1, label=office_label)
        rank.scatter([50], [data.loc[data.target_share_pct == 50, "at_or_below_pct"].iloc[0]],
                     color=color, s=22, zorder=4)
    rank.set_title("Enacted map’s rank among saved plans", loc="left", size=11, weight="bold")
    rank.set_ylim(-1, 101)
    rank.set_ylabel("Plans at or below enacted")
    rank.set_xlabel("Target statewide Democratic share of the two-party vote", labelpad=7)
    rank.legend(loc="upper center", fontsize=8, frameon=False, ncols=2)
    rank.yaxis.set_major_formatter(PercentFormatter(100))
    for ax in [*axes, rank]:
        ax.set_xlim(40, 60)
        ax.set_xticks([40, 45, 50, 55, 60])
        ax.axvline(50, color="#61717b", ls=":", lw=1.1, zorder=0)
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", alpha=.18)
        ax.xaxis.set_major_formatter(PercentFormatter(100, decimals=0))
    fig.text(.095, .035, "Each grid point applies a proportional two-party swing at fixed turnout. Ties count toward rank.",
             size=9, color="#435866")
    fig.savefig(output / f"{state}_vote_share.png", dpi=190)
    with matplotlib.rc_context({"svg.hashsalt": "equal-vote-share-2024"}):
        fig.savefig(output / f"{state}_vote_share.svg", metadata={"Date": None})
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    rows = []
    for state, cfg in STATES.items():
        rows.extend(compare_votes(state, cfg, *read_state(state, cfg)))
    frame = pd.DataFrame(rows)
    counts = Counter(frame.state)
    if counts != {"nc": 246, "tx": 1107}:
        raise ValueError("Unexpected vote-share comparison coverage")
    args.output.mkdir()
    frame.to_csv(args.output / "vote_share_grid.csv", index=False)
    for state, cfg in STATES.items():
        plot(state, cfg, frame, args.output)
    provenance = {
        "method": "For increases, transfer the same fraction of Republican votes to Democrats in each unit. "
                  "For decreases, transfer the same fraction of Democratic votes to Republicans. "
                  "Keep two-party turnout fixed, preserve the ordering of local vote shares, "
                  "and compare exact integer-scaled margins without rounding transferred votes.",
        "rank": "Inclusive share of saved draws with a Democratic seat count at or below the enacted score.",
        "targets_pct": [100 * target / DENOMINATOR for target in TARGETS],
        "warmup": 500, "checkpoint_interval": 100, "sources": STATES,
        "runtime": {"python": sys.version, "numpy": np.__version__, "pandas": pd.__version__,
                    "matplotlib": matplotlib.__version__},
        "scorer_sha256": sha(__file__),
        "results_sha256": {path.name: sha(path) for path in sorted(args.output.iterdir())},
    }
    (args.output / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")


if __name__ == "__main__":
    main()
