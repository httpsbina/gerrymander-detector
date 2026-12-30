"""Build paired electoral and geographic results from registered reference ensembles."""

import argparse
import hashlib
import json
from importlib.metadata import version
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import arviz as az
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
CORE = PROJECT / "httpsbina/gerrymander-detector"
PAPER = PROJECT / "httpsbina/gerrymander-paper-cleanup"
REDRAW = PROJECT / "redraw-comparison-20261124"
sys.path[:0] = [str(CORE), str(REDRAW)]
from inputs import NAMES, STATES, blocks, sources
from src.analysis.audit_rebuild_campaign import diagnostics
import paper

paper.__path__.append(str(PAPER / "paper"))
from paper.geographic_clustering import scores as clustering_scores
from paper.geographic_continue import Geography
from paper.geographic_refinement import boundary_scores, moment_radius
from paper.parallel_analysis import radial_statistics

KEYS = ["seed", "step", "plan_hash"]
ELECTORAL = {
    "observed_seats": "D seats at actual vote share",
    "parity_seats": "D seats at 50%",
    "majority_tipping_pct": "Majority threshold (%)",
    "continuous_maximum_1_5": "Largest gain in 1.5 points",
}
GEOGRAPHIC = {
    "mean_distance_km": "Mean population distance (km)",
    "normalized_rms_radius": "Normalized population radius",
    "silhouette": "Population silhouette",
    "mean_polsby_popper": "Mean Polsby–Popper compactness",
}
REFERENCE_TAGS = {"nc": "nc-geographic-45000", "tx": "texas-geographic-400000"}
GEOGRAPHY_REVIEW = PAPER / "paper/reviews/parallel-comparison-20261118"
MEASUREMENT_CACHE = PAPER / "outputs/analysis/geographic_measurement_20261109"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_text())


def pin(path, pins, expected=None):
    actual = digest(path)
    if expected is not None and actual != expected:
        raise ValueError(f"Checksum differs for {path}")
    pins[str(path.relative_to(PROJECT))] = actual
    return path


def pin_csv(folder, name, pins):
    provenance = pin(folder / "provenance.json", pins)
    return pd.read_csv(pin(folder / name, pins, read_json(provenance)["output_sha256"][name]),
                       float_precision="round_trip")


def pair(left, right, columns):
    if left[KEYS].isna().any().any() or right[KEYS].isna().any().any():
        raise ValueError("Missing checkpoint identity")
    joined = left.merge(right[KEYS + list(columns)], on=KEYS, how="outer",
                        validate="one_to_one", indicator=True)
    if not joined["_merge"].eq("both").all():
        raise ValueError("Checkpoint identities differ across score tables")
    return joined.drop(columns="_merge")


def verify_coverage(draws, definitions):
    expected = {(cohort, seed): np.arange(spec["warmup"] + 99, spec["steps"], 100)
                for cohort, spec in definitions.items() for seed in spec["seeds"]}
    observed = draws.groupby(["cohort", "seed"], sort=False)
    if set(observed.groups) != expected.keys():
        raise ValueError("Missing or unexpected cohort or chain")
    for key, chain in observed:
        if not np.array_equal(np.sort(chain.step), expected[key]):
            raise ValueError(f"Unexpected steps for {key}")


def rank_summary(samples, value):
    lower, equal = samples < value, samples == value
    indicator = lower | equal
    constant = indicator.all() or not indicator.any()
    mcse = None if constant else float(az.mcse(indicator.astype(float), method="mean"))
    if mcse is not None and not np.isfinite(mcse):
        mcse = None
    return {
        "value": value, "q05": float(np.quantile(samples, .05)), "median": float(np.median(samples)),
        "q95": float(np.quantile(samples, .95)), "below": int(lower.sum()), "tied": int(equal.sum()),
        "above": int((samples > value).sum()), "at_or_below_fraction": float(indicator.mean()),
        "rank_mcse": mcse,
        "rank_mcse_status": ("finite" if mcse is not None else
                             "constant indicator" if constant else "unavailable"),
    }


def summarize(draws, metrics, maps):
    result = {}
    for cohort, group in [("Pooled", draws), *list(draws.groupby("cohort", sort=True))]:
        ordered = [chain.sort_values("step") for _, chain in group.groupby("seed", sort=True)]
        result[cohort] = {}
        for metric in metrics:
            samples = np.stack([chain[metric].to_numpy(float) for chain in ordered])
            if not np.isfinite(samples).all():
                raise ValueError(f"Nonfinite values for {cohort}/{metric}")
            report = diagnostics(samples)
            result[cohort][metric] = {"draws": samples.size, "diagnostics": report,
                                      "eligible": report["all_finite"] and not report["screening_flags"],
                                      "maps": {name: rank_summary(samples, scores[metric])
                                               for name, scores in maps.items()}}
    for metric in metrics:
        result["Pooled"][metric]["eligible"] = all(group[metric]["eligible"] for group in result.values())
    return result


def draw_figure(path, state, panels, metrics):
    fig, axes = plt.subplots(len(panels), len(metrics), squeeze=False,
                             figsize=(3.15 * len(metrics), 2.7 * len(panels) + .55))
    for row, (title, frame, pooled) in enumerate(panels):
        for col, (metric, label) in enumerate(metrics.items()):
            ax = axes[row, col]
            entry = pooled[metric]
            if entry["eligible"]:
                ax.hist(frame[metric], bins="auto", color="#53728b", alpha=.84)
                for index, (name, score) in enumerate(entry["maps"].items()):
                    ax.axvline(score["value"], color=("#d87d21", "#9d193e")[index % 2],
                               linestyle=("--", "-")[index % 2], linewidth=2, label=name)
                if col == 0:
                    ax.legend(frameon=False, fontsize=8)
            else:
                ax.text(.5, .5, "Convergence pending", ha="center", va="center", transform=ax.transAxes)
            ax.set_xlabel(label, fontsize=9)
            if col == 0:
                ax.set_ylabel(f"{title}\nSaved maps", fontsize=9)
            ax.spines[["top", "right"]].set_visible(False)
    fig.suptitle(state, x=.06, ha="left", fontsize=15, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, .93))
    fig.savefig(path, dpi=170)
    plt.close(fig)


def measure_enacted(state, cache, block_votes, known):
    measures = cache.states[state]
    atoms = measures["atoms"]
    plans = dict(zip(NAMES[state], ("DISTRICT_2023", "DISTRICT_2025")))
    result = {}
    for plan, column in plans.items():
        if state == "tx" and column == "DISTRICT_2023":
            by_unit = block_votes.groupby("UNIT")[column]
            if not by_unit.nunique().eq(1).all() or set(atoms.unit) != set(by_unit.groups):
                raise ValueError("Previous Texas assignment splits the measurement units")
            labels = atoms.unit.map(by_unit.first()).to_numpy(int)
        else:
            labels = atoms[f"enacted_{column[-4:]}"].to_numpy(int)
        if set(labels) != set(range(1, STATES[state]["districts"] + 1)):
            raise ValueError(f"Incomplete geographic assignment for {plan}")
        pp, _, _ = boundary_scores(measures["area"], measures["perimeter"], measures["edges"], labels)
        radius, _ = moment_radius(*(atoms[x].to_numpy() for x in ("population", "sx", "sy", "q")), labels)
        radial, _ = radial_statistics(measures["points"], measures["population"],
                                      labels[measures["block_atoms"]])
        silhouette = clustering_scores(measures["sample"], labels[measures["sample_atoms"]],
                                       measures["distance"])["silhouette"]
        result[plan] = {"mean_distance_km": float(radial["mean_distance_km"]),
                        "normalized_rms_radius": float(radius), "silhouette": float(silhouette),
                        "mean_polsby_popper": float(pp.mean())}
        if plan in known:
            np.testing.assert_allclose(list(result[plan].values()), list(known[plan].values()),
                                       rtol=1e-10, atol=1e-10)
    return result


def build_state(state, destination, pins, registry, reference, historical, enacted_geo, cache):
    cfg = STATES[state]
    tag = REFERENCE_TAGS[state]
    entry = registry["nc" if state == "nc" else "texas"]
    tagged = subprocess.check_output(["git", "-C", str(CORE), "show", f"{tag}:{entry}"])
    freeze_path = pin(CORE / entry, pins, hashlib.sha256(tagged).hexdigest())
    freeze = read_json(freeze_path)
    archive_path = next(name for name in freeze["checksums"] if name.endswith("/geographic_scores.csv"))
    archive = pin(CORE / archive_path, pins, freeze["checksums"][archive_path])
    if freeze["status"] != "primary_convergence_frozen":
        raise ValueError("Expected a registered frozen reference")
    snapshot, election, hashes, models = sources(state)
    definitions = snapshot["experiments"]
    snapshot_path = pin(CORE / freeze["manifest"], pins, freeze["checksums"][freeze["manifest"]])
    if snapshot != read_json(snapshot_path):
        raise ValueError("Electoral snapshot differs from the registered freeze")
    for name in hashes:
        if name.endswith(("blocks_master.csv", "_blocks_csv.zip")):
            pin(CORE / name, pins, hashes[name])
    if state == "tx":
        pin(REDRAW / "inputs/planc2193_blk.zip", pins)
    election_dir = PROJECT / f"{state}-election-comparison-20261124"
    for name in ("results.json", "checkpoint_scores.csv"):
        pin(election_dir / "replay" / name, pins)
    pin(election_dir / "score.py", pins)
    geography = pd.read_csv(archive, float_precision="round_trip")
    if not geography.state.eq(state).all():
        raise ValueError("Unexpected state in geographic archive")
    geography = geography.loc[geography.step >= 500, KEYS + ["group", *GEOGRAPHIC]]
    draws = pair(geography.rename(columns={"group": "cohort"}), election, [m["office"] for m in models])
    verify_coverage(draws, definitions)
    plan_names = NAMES[state]
    named_geography = {
        name: {metric: float(row[metric]) for metric in GEOGRAPHIC}
        for name, label in zip(plan_names, ("enacted_2023", "enacted_2025"))
        for row in enacted_geo[(enacted_geo.state == state) & (enacted_geo.group == label)].to_dict("records")
    }
    if plan_names[-1] not in named_geography:
        raise ValueError("Missing current enacted geographic scores")
    blocks_frame, votes = blocks(state, hashes, models)
    named_geography = measure_enacted(state, cache, blocks_frame, named_geography)
    geo_summary = summarize(draws, GEOGRAPHIC, named_geography)
    draw_figure(destination / "geographic.png", cfg["name"],
                [("Geography", draws, geo_summary["Pooled"])], GEOGRAPHIC)

    result = {"reference_tag": tag, "reference_manifest_sha256": digest(freeze_path),
              "steps_per_chain": freeze["steps_per_chain"], "paired_maps": len(draws),
              "election_year": 2024, "geographic": geo_summary, "electoral": {},
              "geographic_maps_scored": list(named_geography)}
    panels = []
    for i, model in enumerate(models):
        office = model["office"]
        values = reference[(reference.state == state) & (reference.contest == office)]
        matched = pair(draws, values, list(ELECTORAL)[1:]).rename(columns={office: "observed_seats"})
        dem, rep = votes[:, i, :].T
        maps = {}
        for name, column in zip(plan_names, ("DISTRICT_2023", "DISTRICT_2025")):
            labels = blocks_frame[column].to_numpy(int)
            scores = historical[(historical.state == state) & (historical.contest == office)
                                & (historical["map"] == name) & (historical.swing == "proportional")
                                & (historical.width_pp == 1.5)]
            row, = scores.to_dict("records")
            maps[name] = {"observed_seats": int((np.bincount(labels, weights=dem)
                                               > np.bincount(labels, weights=rep)).sum()),
                          "parity_seats": int(row["parity_seats"]),
                          "majority_tipping_pct": float(row["majority_tipping_share_pct"]),
                          "continuous_maximum_1_5": int(row["continuous_gain"])}
        summary = summarize(matched, ELECTORAL, maps)
        result["electoral"][office] = {"statewide_democratic_share": int(dem.sum()) / int((dem + rep).sum()),
                                       "cohorts": summary}
        panels.append((office, matched, summary["Pooled"]))
        matched.to_csv(destination / f"paired_{i + 1}.csv", index=False, lineterminator="\n")
    draw_figure(destination / "electoral.png", cfg["name"], panels, ELECTORAL)
    result["screen_pass"] = {
        "geographic": all(row["eligible"] for row in geo_summary["Pooled"].values()),
        "electoral": all(row["eligible"] for entry in result["electoral"].values()
                         for row in entry["cohorts"]["Pooled"].values()),
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    destination = args.destination.resolve()
    if destination.exists():
        raise FileExistsError(destination)
    pins = {}
    registry = read_json(pin(CORE / "configs/paper_freezes.json", pins))
    reference = pin_csv(REDRAW / "proportional", "reference_draws.csv", pins)
    historical = pin_csv(REDRAW / "historical", "map_summary.csv", pins)
    artifacts = read_json(pin(GEOGRAPHY_REVIEW / "artifacts.json", pins))
    enacted_geo = GEOGRAPHY_REVIEW / "paired_presidential.csv"
    scores = pd.read_csv(pin(enacted_geo, pins, artifacts["files"][str(enacted_geo.relative_to(PAPER))]),
                         float_precision="round_trip")
    inventory = read_json(pin(MEASUREMENT_CACHE / "inventory.json", pins))
    for definition in inventory["states"].values():
        for name, expected in definition["outputs"].items():
            pin(MEASUREMENT_CACHE / name, pins, expected)
    for name in ("geographic_continue", "geographic_clustering", "geographic_geometry",
                 "geographic_refinement", "parallel_analysis"):
        pin(PAPER / "paper" / f"{name}.py", pins)
    pin(PAPER / "paper/reviews/compactness-mechanisms-20261109/scores.csv", pins)
    cache = Geography(CORE, PAPER, MEASUREMENT_CACHE)
    for path in (Path(__file__), REDRAW / "inputs.py", REDRAW / "ensemble.py", REDRAW / "historical.py",
                 PROJECT / "seat-gain-window-20261124/scan.py",
                 PROJECT / "vote-share-comparison-20261124/compare.py",
                 CORE / "src/analysis/audit_rebuild_campaign.py"):
        pin(path, pins)
    with TemporaryDirectory(dir=destination.parent, prefix=".paired-freeze-") as scratch:
        bundle = Path(scratch) / "bundle"
        bundle.mkdir()
        screens = {}
        for state in REFERENCE_TAGS:
            folder = bundle / state
            folder.mkdir()
            report = build_state(state, folder, pins, registry, reference, historical, scores, cache)
            (folder / "results.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
            screens[state] = report["screen_pass"]
        receipt = {"scope": "Paired 2024 electoral and population-based geographic comparisons",
                   "screen_pass": screens,
                   "python": sys.version, "versions": {name: version(name) for name in
                       ("arviz", "gerrychain", "geopandas", "matplotlib", "numpy", "pandas")},
                   "input_sha256": dict(sorted(pins.items())),
                   "output_sha256": {str(path.relative_to(bundle)): digest(path)
                                     for path in sorted(bundle.rglob("*")) if path.is_file()}}
        manifest = bundle / "manifest.json"
        manifest.write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n")
        (bundle / "manifest.sha256").write_text(f"{digest(manifest)}  manifest.json\n")
        if destination.exists():
            raise FileExistsError(destination)
        bundle.rename(destination)


if __name__ == "__main__":
    main()
