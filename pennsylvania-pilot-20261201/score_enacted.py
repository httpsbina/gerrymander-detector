"""Measure the enacted Carter plan using validated Census population and boundaries."""

import argparse
import json
from pathlib import Path
import sys

import geopandas as gpd
import numpy as np

from preflight import HERE, INPUTS, read_assignments, reconcile_ids, sha

PROJECT = HERE.parent
PAPER = PROJECT / "httpsbina/gerrymander-paper-cleanup"
sys.path.insert(0, str(PAPER))
from paper.geographic_clustering import scores
from paper.geographic_refinement import sample_points
from paper.parallel_analysis import radial_statistics


def score():
    preflight = json.loads((HERE / "preflight.json").read_text())
    for name in ("pa-2020-blocks.zip", "carter-court-blocks.xlsx", "carter-shapefile.zip"):
        if sha(INPUTS / name) != preflight["input_sha256"][name]:
            raise ValueError(f"Preflight input changed: {name}")
    blocks = gpd.read_file(f"zip://{INPUTS / 'pa-2020-blocks.zip'}", columns=["GEOID20", "POP20"])
    assignment = read_assignments(INPUTS / "carter-court-blocks.xlsx", ["Block", "DistrictID:1"])
    blocks = reconcile_ids(blocks, assignment, "POP20").rename(columns={"POP20": "TOTPOP"})
    if blocks.geometry.isna().any() or blocks.geometry.is_empty.any():
        raise ValueError("Incomplete Census block geometry")
    districts = gpd.read_file(f"zip://{INPUTS / 'carter-shapefile.zip'}").to_crs(5070)
    if set(districts.DISTRICT.astype(int)) != set(range(1, 18)) or not districts.geometry.is_valid.all():
        raise ValueError("Incomplete or invalid Carter district boundaries")
    centroid = blocks.to_crs(5070).geometry.centroid
    points = np.column_stack((centroid.x, centroid.y))
    labels = blocks.CONG_DIST.to_numpy(int)
    population = blocks.TOTPOP.to_numpy()
    radial, per_district = radial_statistics(points, population, labels)
    center = np.average(points, axis=0, weights=population)
    statewide_rms = np.sqrt(np.average(((points - center) ** 2).sum(axis=1), weights=population))
    indices, sample = sample_points(blocks, points, 20261109)
    compactness = 4 * np.pi * districts.geometry.area / districts.geometry.length.pow(2)
    return {"stage": "enacted_geographic_measurements", "research_ready": False,
            "scope": "Carter plan measurements, with reference-ensemble ranks pending",
            "measurement_crs": "EPSG:5070", "silhouette_seed": 20261109, "silhouette_draws": len(indices),
            "federal_2020_centroid_rows": len(blocks), "districts": len(districts),
            "mean_distance_km": radial["mean_distance_km"],
            "normalized_rms_radius": radial["rms_distance_km"] * 1000 / float(statewide_rms),
            "silhouette": scores(sample, labels[indices])["silhouette"],
            "mean_polsby_popper_official_shapes": float(compactness.mean()),
            "district_population_distance": per_district,
            "preflight_sha256": sha(HERE / "preflight.json"),
            "measurement_source_sha256": {name: sha(PAPER / "paper" / f"{name}.py")
                                          for name in ("geographic_clustering", "geographic_refinement",
                                                       "parallel_analysis")}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = score()
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
