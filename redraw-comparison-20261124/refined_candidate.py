"""Prepare a separate Texas sampler input from the validated connected parts."""

import argparse
import json
from pathlib import Path

from gerrychain import Graph
import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import shapely

from graph_preflight import CACHE
from inputs import HERE, blocks, checked, sha, sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    _, _, hashes, models = sources("tx")
    frame, _ = blocks("tx", hashes, models)
    receipt_path = HERE / "block_parts/provenance.json"
    receipt = json.loads(receipt_path.read_text())
    if receipt["blocks_spanning_multiple_parts"]:
        raise ValueError("Some Census blocks still need an assignment")
    source = HERE / "block_parts/block_part_assignments.csv"
    assigned = pd.read_csv(checked(source, receipt["output_sha256"][source.name]), dtype={"GEOID20": str})
    n = len(frame)
    frame = frame.merge(assigned, on="GEOID20", validate="one_to_one")
    if len(frame) != n or frame.polygon_part.isna().any():
        raise ValueError("Block coverage differs")
    inventory = json.loads((CACHE / "inventory.json").read_text())["states"]["tx"]
    atom_file = CACHE / "tx_atoms.gpkg"
    geo = gpd.read_file(checked(atom_file, inventory["outputs"][atom_file.name]), layer="atoms")
    parts, atom_index = shapely.get_parts(geo.geometry.to_numpy(), return_index=True)
    fields = ["TOTPOP", *(col for model in models for col in model["columns"])]
    mapping = frame.groupby("polygon_part")
    districts = ["DISTRICT_2023", "DISTRICT_2025"]
    if (mapping[districts + ["COUNTY_FIPS"]].nunique() != 1).to_numpy().any():
        raise ValueError("Part has inconsistent district or county labels")
    by_part = mapping[fields].sum()
    if not np.array_equal(by_part.index.to_numpy(), np.arange(len(parts))):
        raise ValueError("A polygon part has no source Census block")
    if not np.array_equal(by_part[fields].sum(), frame[fields].sum()):
        raise ValueError("Aggregated totals differ")
    by_part[districts + ["COUNTY_FIPS"]] = mapping[districts + ["COUNTY_FIPS"]].first()
    by_part["UNIQUE_ID"] = [f"part-{i:05d}" for i in by_part.index]
    by_part["PARENT_ATOM"] = geo.atom.to_numpy()[atom_index]
    by_part = by_part.rename(columns={"DISTRICT_2023": "CONG_DIST_2021", "DISTRICT_2025": "CONG_DIST"})
    candidate = gpd.GeoDataFrame(by_part, geometry=parts, crs=geo.crs)
    args.output.mkdir()
    path = args.output / "refined_tx_parts.gpkg"
    candidate.to_file(path, layer="precincts", index=False)
    saved = gpd.read_file(path, layer="precincts")
    if not saved.is_valid.all() or saved.is_empty.any():
        raise ValueError("Reopened geometry failed validation")
    graph = Graph.from_geodataframe(saved, adjacency="rook")
    topology = json.loads((HERE / "graph_preflight/provenance.json").read_text())
    if (not nx.is_connected(graph) or len(graph) != len(parts)
            or graph.number_of_edges() != topology["polygon_part_rook_edges"]):
        raise ValueError("Sampler topology disagrees with independent part-graph preflight")
    maximums = {}
    for col in ["CONG_DIST_2021", "CONG_DIST"]:
        if not all(nx.is_connected(graph.subgraph(part.index)) for _, part in saved.groupby(col)):
            raise ValueError(f"Noncontiguous starting plan: {col}")
        populations = saved.groupby(col).TOTPOP.sum()
        maximums[col] = float(np.max(np.abs(populations / populations.mean() - 1)))
        if len(populations) != 38 or maximums[col] > .001:
            raise ValueError(f"Starting plan fails frozen Texas population tolerance: {col}")
    summary = {"nodes": len(graph), "edges": graph.number_of_edges(),
               "connected": True, "maximum_population_deviation": maximums,
               "input_totals": {name: int(saved[name].sum()) for name in fields},
               "candidate_sha256": sha(path), "scorer_sha256": sha(__file__),
               "block_part_receipt_sha256": sha(receipt_path),
               "simulation_status": "Validated inputs for a separate pilot"}
    (args.output / "provenance.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
