"""Check both Texas assignments on the existing block-derived geometry."""

import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
import shapely

from inputs import HERE, PROJECT, blocks, checked, sha, sources

CACHE = PROJECT / "httpsbina/gerrymander-paper-cleanup/outputs/analysis/geographic_measurement_20261109"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    _, _, hashes, models = sources("tx")
    frame, _ = blocks("tx", hashes, models)
    inv = json.loads((CACHE / "inventory.json").read_text())["states"]["tx"]
    geo = gpd.read_file(checked(CACHE / "tx_atoms.gpkg", inv["outputs"]["tx_atoms.gpkg"]), layer="atoms")
    archive = np.load(checked(CACHE / "tx_edges.npz", inv["outputs"]["tx_edges.npz"]))
    frame["atom"] = frame.UNIT + "|enacted25-" + frame.DISTRICT_2025.astype(str)
    atoms = frame.groupby("atom").agg(population=("TOTPOP", "sum"),
                                     old_count=("DISTRICT_2023", "nunique"),
                                     old=("DISTRICT_2023", "first"),
                                     new=("DISTRICT_2025", "first"))
    if not geo.atom.is_unique or set(geo.atom) != set(atoms.index):
        raise ValueError("Measurement geography does not match the block overlay")
    atoms = atoms.loc[geo.atom]
    if ((atoms.old_count != 1).any() or not np.array_equal(geo.population, atoms.population)
            or not np.array_equal(geo.enacted_2025, atoms.new)
            or not geo.is_valid.all() or geo.is_empty.any()):
        raise ValueError("Invalid measurement geometry or inconsistent assignments")
    left, right = archive["left"], archive["right"]
    if ((archive["length"] <= 0).any() or left.max() >= len(geo) or right.max() >= len(geo)):
        raise ValueError("Inconsistent shared-boundary edges")
    shape = (len(geo), len(geo))
    adjacency = coo_matrix((np.ones(len(left), dtype=np.int8), (left, right)), shape=shape).tocsr()
    components, labels = connected_components(adjacency, directed=False)
    parts = shapely.get_num_geometries(geo.geometry.to_numpy())
    polygons, atom_index = shapely.get_parts(geo.geometry.to_numpy(), return_index=True)
    pairs = shapely.STRtree(polygons).query(polygons, predicate="intersects")
    first, second = pairs[:, pairs[0] < pairs[1]]
    shared = shapely.intersection(polygons[first], polygons[second])
    if (shapely.area(shared) > 0).any():
        raise ValueError("Connected-part geometry has overlaps")
    rook = shapely.length(shared) > 0
    part_graph = coo_matrix((np.ones(rook.sum(), dtype=np.int8), (first[rook], second[rook])),
                            shape=(len(polygons), len(polygons))).tocsr()
    part_components, _ = connected_components(part_graph, directed=False)
    ideal = atoms.population.sum() / 38
    rows = []
    for name, column in (("PLANC2193", "old"), ("PLANC2333", "new")):
        for district in range(1, 39):
            index = np.flatnonzero(atoms[column].to_numpy() == district)
            count, subgroups = connected_components(adjacency[index][:, index], directed=False)
            population = atoms.population.iloc[index].to_numpy()
            by_component = np.bincount(subgroups, weights=population)
            part_index = np.flatnonzero(atoms[column].to_numpy()[atom_index] == district)
            part_count, _ = connected_components(part_graph[part_index][:, part_index], directed=False)
            rows.append({"map": name, "district": district, "population": int(population.sum()),
                         "population_deviation_fraction": population.sum() / ideal - 1,
                         "atom_count": len(index), "atom_graph_components": count,
                         "inhabited_atom_graph_components": int((by_component > 0).sum()),
                         "population_outside_largest_component": int(population.sum() - by_component.max()),
                         "multipart_atoms": int((parts[index] > 1).sum()),
                         "polygon_part_rook_components": part_count})
    args.output.mkdir()
    pd.DataFrame(rows).to_csv(args.output / "district_topology.csv", index=False)
    record = {"atoms": len(geo), "shared_boundary_edges": len(left), "raw_rook_components": components,
              "raw_rook_components_with_population": int((np.bincount(labels, weights=atoms.population) > 0).sum()),
              "multipart_atoms": int((parts > 1).sum()), "polygon_parts": int(parts.sum()),
              "polygon_part_rook_components": part_components,
              "polygon_part_rook_edges": int(rook.sum()),
              "two_maps_have_exact_block_and_population_coverage": True,
              "overlap_free_source_geometry": inv["positive_area_overlap_pairs"] == 0,
              "graph_role": "Topology preflight on archived measurement atoms and their individual polygon parts. "
                            "Population remains at atom level. A production graph requires a documented island "
                            "and contiguity convention and block-to-part population assignments.",
              "output_sha256": {"district_topology.csv": sha(args.output / "district_topology.csv")},
              "measurement_source_hashes": inv["outputs"], "scorer_sha256": sha(__file__)}
    (args.output / "provenance.json").write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    main()
