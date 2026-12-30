"""Validate a documented precision correction to the Pennsylvania pilot rook graph."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import warnings

import geopandas as gpd
import networkx as nx
import pandas as pd
import shapely
from gerrychain import Graph

from geography import connected_parts
from preflight import HERE, INPUTS, read_assignments, reconcile_ids, sha

BLOCK_PAIR = ("420912005074011", "420912005073006B")
EXPECTED_ISOLATED_UNIT = "091:001123:1|0"
DISTANCE_CRS = 5070
SNAP_TOLERANCES_METERS = (1e-6, 1e-5, 1e-4)
MIN_CARTER_AREA_FRACTION = 1 - 1e-8


def shared_boundary_evidence(first, second):
    """Require a stable, positive boundary after a microscopic symmetric snap."""
    a, b = first.boundary, second.boundary
    lengths = [{"tolerance_m": tolerance,
                "first_to_second_m": float(shapely.snap(a, b, tolerance).intersection(b).length),
                "second_to_first_m": float(shapely.snap(b, a, tolerance).intersection(a).length)}
               for tolerance in SNAP_TOLERANCES_METERS]
    observed = [row[direction] for row in lengths
                for direction in ("first_to_second_m", "second_to_first_m")]
    distance = float(first.distance(second))
    if not (distance <= min(SNAP_TOLERANCES_METERS)
            and min(observed) >= 1 and max(observed) - min(observed) <= .001):
        raise ValueError("Candidate boundary is absent or unstable under precision sensitivity")
    return {"original_gap_m": distance, "original_shared_boundary_m": float(a.intersection(b).length),
            "precision_sensitivity": lengths}


def graph_edges(graph, units):
    return {tuple(sorted((units.at[a, "UNIQUE_ID"], units.at[b, "UNIQUE_ID"])))
            for a, b in graph.edges}


def district_components(graph, units):
    return {str(district): nx.number_connected_components(graph.subgraph(group.index))
            for district, group in units.groupby("CONG_DIST")}


def validate(output):
    preflight = json.loads((HERE / "preflight.json").read_text())
    audited_path = HERE / "geography-topology-audit/report.json"
    audited = json.loads(audited_path.read_text())
    for name in ("pa-adjusted-vtd.zip", "carter-blocks.csv", "carter-shapefile.zip"):
        if sha(INPUTS / name) != preflight["input_sha256"][name]:
            raise ValueError(f"Preflight input changed: {name}")
    original = gpd.read_file(f"zip://{INPUTS / 'pa-adjusted-vtd.zip'}!Geography/WP_Blocks.shp",
                             columns=["GEOID20", "P0010001", "FIPS", "VTD"])
    assignment = read_assignments(INPUTS / "carter-blocks.csv", ["GEOID20", "DISTRICT"])
    source = reconcile_ids(original, assignment, "P0010001")
    if not source.geometry.is_valid.all() or source.geometry.is_empty.any():
        raise ValueError("Invalid adjusted block geometry")
    source["unit"] = source.FIPS + ":" + source.VTD + ":" + source.CONG_DIST.astype(str)
    blocks, units = connected_parts(source)
    units = units.sort_values("UNIQUE_ID").reset_index(drop=True)
    with warnings.catch_warnings(record=True) as messages:
        warnings.simplefilter("always")
        graph = Graph.from_geodataframe(units, adjacency="rook", cols_to_add=["TOTPOP", "CONG_DIST"])
    before = graph_edges(graph, units)
    old_components = district_components(graph, units)
    if (len(units), len(before), old_components) != (
            audited["units"], audited["rook_edges"], audited["components_by_district"]):
        raise ValueError("The original statewide graph did not reproduce")
    lookup = units.reset_index().set_index("UNIQUE_ID")["index"]
    matching = blocks.set_index("GEOID20").loc[list(BLOCK_PAIR)].to_crs(DISTANCE_CRS)
    pair = matching.UNIQUE_ID.to_list()
    if pair[0] != EXPECTED_ISOLATED_UNIT or len(set(pair)) != 2 or not matching.CONG_DIST.eq(1).all():
        raise ValueError("The proposed edge does not connect the documented units")
    first, second = lookup.loc[pair].tolist()
    district = graph.subgraph(units.index[units.CONG_DIST.eq(1)])
    if nx.has_path(district, first, second):
        raise ValueError("The edge does not connect the two District 1 components")
    shape = gpd.read_file(f"zip://{INPUTS / 'carter-shapefile.zip'}").to_crs(DISTANCE_CRS)
    carter, = shape.loc[shape.DISTRICT.astype(int).eq(1), "geometry"]
    fractions = [float(block.intersection(carter).area / block.area) for block in matching.geometry]
    if min(fractions) < MIN_CARTER_AREA_FRACTION:
        raise ValueError("Blocks differ from the official Carter geography")
    evidence = shared_boundary_evidence(*matching.geometry)
    # Preserve all original polygons and add only the source-supported rook edge.
    graph.add_edge(first, second)
    after = graph_edges(graph, units)
    components = district_components(graph, units)
    expected = {tuple(sorted(pair))}
    if after - before != expected or before - after or set(components.values()) != {1}:
        raise ValueError("Unexpected statewide adjacency change")
    if units.TOTPOP.sum() != 13002700 or len(blocks) != audited["rows"]:
        raise ValueError("The correction changed block or population coverage")
    report = {"status": "district_1_topology_validated", "paired_pilot_ready": False,
              "units": len(units), "blocks": len(blocks), "population": int(units.TOTPOP.sum()),
              "old_rook_edges": len(before), "new_rook_edges": len(after),
              "added_edges": sorted(expected), "removed_edges": [],
              "old_district_components": old_components, "district_components": components,
              "source_blocks": list(BLOCK_PAIR), "official_district_1_coverage": fractions,
              "minimum_official_district_1_coverage": MIN_CARTER_AREA_FRACTION,
              "measurement_crs": f"EPSG:{DISTANCE_CRS}", **evidence,
              "polygon_coordinates_changed": False,
              "remaining_positive_area_overlap_pairs": audited["positive_area_overlap_pairs"],
              "remaining_total_overlap_square_meters": audited["total_projected_overlap_square_meters"],
              "original_graph_warnings": [str(m.message).split("Indices of overlaps:")[0].strip()
                                          for m in messages],
              "input_sha256": {name: preflight["input_sha256"][name]
                               for name in ("pa-adjusted-vtd.zip", "carter-blocks.csv", "carter-shapefile.zip")},
              "original_graph_audit_sha256": sha(audited_path),
              "code_sha256": sha(Path(__file__)), "unit_builder_sha256": sha(HERE / "geography.py")}
    if output.exists():
        raise FileExistsError(output)
    with TemporaryDirectory(dir=output.parent) as temp:
        bundle = Path(temp) / "validated-topology"
        bundle.mkdir()
        pd.DataFrame(sorted(after), columns=["unit_a", "unit_b"]).to_csv(bundle / "rook_edges.csv", index=False)
        blocks[["GEOID20", "UNIQUE_ID", "P0010001"]].to_csv(bundle / "block_to_unit.csv", index=False)
        units.to_file(bundle / "units.gpkg", layer="precincts", index=False)
        report["output_sha256"] = {p.name: sha(p) for p in sorted(bundle.iterdir())}
        (bundle / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        bundle.rename(output)
    print(json.dumps({key: report[key] for key in
                      ("status", "added_edges", "old_rook_edges", "new_rook_edges", "district_components")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    validate(parser.parse_args().output)
