"""Use one population and boundary support for Carter and all PA pilot draws."""
from functools import lru_cache
import json

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial.distance import cdist
import shapely

from preflight import HERE, INPUTS, sha
from score_enacted import radial_statistics, scores, sample_points
from run_pilot import DATA


class Measurement:
    def __init__(self):
        units = gpd.read_file(DATA, layer="precincts").to_crs(5070)
        mapping_path = HERE / "validated-topology/block_to_unit.csv"
        topology = json.loads((mapping_path.parent / "report.json").read_text())
        if sha(mapping_path) != topology["output_sha256"][mapping_path.name]:
            raise ValueError("Changed adjusted-block crosswalk")
        parts = pd.read_csv(mapping_path, dtype={"GEOID20": str}).sort_values("GEOID20")
        parts["parent"] = parts.GEOID20.str[:15]
        parent_path = INPUTS / "pa-2020-blocks.zip"
        preflight = json.loads((HERE / "preflight.json").read_text())
        if sha(parent_path) != preflight["input_sha256"][parent_path.name]:
            raise ValueError("Changed federal population geometry")
        parents = gpd.read_file(f"zip://{parent_path}", columns=["GEOID20", "POP20"]).sort_values("GEOID20")
        parents = parents.set_index("GEOID20").rename(columns={"POP20": "TOTPOP"})
        pd.testing.assert_series_equal(parts.groupby("parent").P0010001.sum(), parents.TOTPOP,
                                       check_names=False, check_dtype=False)
        centers = parents.to_crs(5070).geometry.centroid
        coordinates = np.column_stack((centers.x, centers.y))
        self.points = coordinates[parents.index.get_indexer(parts.parent)]
        self.population = parts.P0010001.to_numpy()
        self.units = pd.Index(units.UNIQUE_ID).get_indexer(parts.UNIQUE_ID)
        if (self.units < 0).any() or not np.array_equal(
                np.bincount(self.units, weights=self.population), units.TOTPOP):
            raise ValueError("Adjusted children do not reconstruct graph-unit population")
        center = np.average(self.points, axis=0, weights=self.population)
        self.rms = np.sqrt(np.average(((self.points - center) ** 2).sum(axis=1), weights=self.population))
        draws, self.sample = sample_points(parents, coordinates, 20261109)
        # Keep the same federal-block draws and coordinates as the enacted audit.
        # If a sampled parent is split, select its adjusted child by population.
        groups = parts.groupby("parent", sort=False).indices
        rng = np.random.default_rng(20261109)
        self.sample_units = []
        for parent in parents.index[draws]:
            children = groups[parent]
            weights = self.population[children]
            child = children[0] if len(children) == 1 else rng.choice(children, p=weights / weights.sum())
            self.sample_units.append(self.units[child])
        self.distances = cdist(self.sample, self.sample)
        self.geometry = units.geometry.to_numpy()
        self.carter = units.CONG_DIST.to_numpy(dtype=int)

    @lru_cache(maxsize=512)
    def compactness(self, members):
        # Direct dissolve handles tiny source polygon overlaps.
        geometry = shapely.union_all(self.geometry[list(members)])
        if not geometry.is_valid or geometry.length <= 0:
            raise ValueError("Invalid dissolved district")
        return 4 * np.pi * geometry.area / geometry.length**2

    def score(self, labels):
        radial, _ = radial_statistics(self.points, self.population, labels[self.units])
        pp = [self.compactness(tuple(np.flatnonzero(labels == district))) for district in np.unique(labels)]
        return {"mean_distance_km": radial["mean_distance_km"],
                "normalized_rms_radius": 1000 * radial["rms_distance_km"] / self.rms,
                "silhouette": scores(self.sample, labels[self.sample_units], self.distances)["silhouette"],
                "mean_polsby_popper": float(np.mean(pp))}

    def verify_carter(self):
        current = self.score(self.carter)
        known = json.loads((HERE / "enacted-geography.json").read_text())
        for key in ("mean_distance_km", "normalized_rms_radius", "silhouette"):
            np.testing.assert_allclose(current[key], known[key], rtol=1e-10, atol=1e-10)
        return {**current, "official_polygon_polsby_popper": known["mean_polsby_popper_official_shapes"]}
