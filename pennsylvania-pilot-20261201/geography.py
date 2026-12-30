"""Build and audit the Pennsylvania Carter-start rook graph for the geographic pilot."""

import argparse
import json
from pathlib import Path
import warnings

import geopandas as gpd
import networkx as nx
import pandas as pd
import shapely
from gerrychain import Graph

from preflight import HERE, INPUTS, read_assignments, reconcile_ids, sha

EPSILON = .001
OVERLAY_RELATIVE_ROUNDOFF = 1e-10


def connected_parts(blocks):
    units = blocks[["unit", "geometry"]].dissolve(by="unit").explode(index_parts=True).reset_index()
    units = units.rename(columns={"level_1": "part"})
    units["UNIQUE_ID"] = units.unit + "|" + units.part.astype(str)
    if not units.geometry.is_valid.all() or not units.geom_type.eq("Polygon").all():
        raise ValueError("Union produced invalid or non-polygon graph parts")
    unique = units[~units.unit.duplicated(keep=False)].set_index("unit").UNIQUE_ID
    blocks = blocks.copy()
    blocks["UNIQUE_ID"] = blocks.unit.map(unique)
    split = blocks[blocks.UNIQUE_ID.isna()].drop(columns="UNIQUE_ID")
    if len(split):
        parts = units[units.unit.duplicated(keep=False)]
        matches = split.sjoin(parts, predicate="covered_by", on_attribute="unit")
        unmatched = split.loc[~split.index.isin(matches.index)]
        if len(unmatched):
            # A dissolve can introduce rounded vertices. Check the overlap
            # area without editing either source polygons or the rook graph.
            candidate = unmatched.sjoin(parts, predicate="intersects", on_attribute="unit")
            area = shapely.area(candidate.geometry.array)
            common = shapely.area(shapely.intersection(
                candidate.geometry.array, parts.loc[candidate.index_right].geometry.array))
            coverage = common / area
            whole = candidate.loc[coverage >= 1 - OVERLAY_RELATIVE_ROUNDOFF]
            competing = candidate.loc[(coverage > OVERLAY_RELATIVE_ROUNDOFF)
                                      & (coverage < 1 - OVERLAY_RELATIVE_ROUNDOFF)]
            matches = pd.concat([matches, whole.loc[~whole.index.isin(competing.index)]])
        if not matches.index.is_unique or set(matches.index) != set(split.index):
            failed = split.loc[~split.index.isin(matches.index), ["GEOID20", "unit", "P0010001"]]
            raise ValueError(f"{len(failed)} adjusted blocks could not be assigned to one connected part: "
                             f"{failed.head(12).to_dict('records')}")
        blocks.loc[matches.index, "UNIQUE_ID"] = matches.UNIQUE_ID
    unit_counts = blocks.groupby("UNIQUE_ID").agg(TOTPOP=("P0010001", "sum"),
                                                   CONG_DIST=("CONG_DIST", "first"),
                                                   county=("FIPS", "first"))
    units = units.merge(unit_counts, left_on="UNIQUE_ID", right_index=True, validate="one_to_one")
    if units.TOTPOP.sum() != blocks.P0010001.sum() or len(unit_counts) != len(units):
        raise ValueError("Connected parts lost geographic pieces or population")
    return blocks, units


def run(output):
    preflight = json.loads((HERE / "preflight.json").read_text())
    for name in ("pa-adjusted-vtd.zip", "carter-blocks.csv"):
        if sha(INPUTS / name) != preflight["input_sha256"][name]:
            raise ValueError(f"Preflight input changed: {name}")
    original = gpd.read_file(f"zip://{INPUTS / 'pa-adjusted-vtd.zip'}!Geography/WP_Blocks.shp",
                             columns=["GEOID20", "P0010001", "FIPS", "VTD"])
    ids = read_assignments(INPUTS / "carter-blocks.csv", ["GEOID20", "DISTRICT"])
    merged = reconcile_ids(original, ids, "P0010001")
    output.mkdir(exist_ok=False)
    usable = merged.geometry.is_valid & ~merged.geometry.is_empty & merged.geometry.notna()
    report = {"stage": "graph_preflight", "research_ready": False, "geographic_pilot_can_run": False,
              "rows": len(merged), "code_sha256": sha(Path(__file__)),
              "overlay_relative_roundoff": OVERLAY_RELATIVE_ROUNDOFF,
              "preflight_sha256": sha(HERE / "preflight.json")}
    if not usable.all():
        report["geometry_failures"] = merged.loc[~usable, ["GEOID20", "FIPS", "VTD", "P0010001",
                                                          "CONG_DIST"]].to_dict("records")
    elif merged[["FIPS", "VTD"]].isna().any().any():
        report["missing_geographic_unit_keys"] = int(merged[["FIPS", "VTD"]].isna().any(axis=1).sum())
    else:
        merged["unit"] = merged.FIPS + ":" + merged.VTD + ":" + merged.CONG_DIST.astype(str)
        try:
            blocks, units = connected_parts(merged)
        except ValueError as failure:
            report["connected_parts_failure"] = str(failure)
        else:
            units = units.sort_values("UNIQUE_ID").reset_index(drop=True)
            with warnings.catch_warnings(record=True) as messages:
                warnings.simplefilter("always")
                graph = Graph.from_geodataframe(units, adjacency="rook", cols_to_add=["TOTPOP", "CONG_DIST"])
            left, right = units.sindex.query(units.geometry, predicate="intersects")
            order = left < right
            overlap = shapely.intersection(units.geometry.array[left[order]], units.geometry.array[right[order]])
            positive = overlap[shapely.area(overlap) > 0]
            areas = gpd.GeoSeries(positive, crs=units.crs).to_crs(5070).area
            components = sorted((len(part) for part in nx.connected_components(graph)), reverse=True)
            districts, disconnected = {}, {}
            for district, part in units.groupby("CONG_DIST"):
                pieces = sorted(nx.connected_components(graph.subgraph(part.index)), key=len, reverse=True)
                districts[str(district)] = len(pieces)
                if len(pieces) > 1:
                    disconnected[str(district)] = [
                        {"unit_count": len(piece), "population": int(units.loc[sorted(piece), "TOTPOP"].sum()),
                         "first_five_units": units.loc[sorted(piece), "UNIQUE_ID"].head().tolist()}
                        for piece in pieces
                    ]
            pop = units.groupby("CONG_DIST").TOTPOP.sum()
            deviation = float((pop / pop.mean() - 1).abs().max())
            report.update({"units": len(units), "rook_edges": graph.number_of_edges(),
                           "graph_component_sizes": components, "components_by_district": districts,
                           "disconnected_district_details": disconnected,
                           "graph_warnings": [str(message.message).split("Indices of overlaps:")[0].strip()
                                              for message in messages],
                           "positive_area_overlap_pairs": len(positive),
                           "maximum_projected_overlap_square_meters": float(areas.max()) if len(areas) else 0.0,
                           "total_projected_overlap_square_meters": float(areas.sum()),
                           "max_abs_pop_dev": deviation, "population_tolerance": EPSILON})
            if (components == [len(units)] and set(districts.values()) == {1}
                    and deviation <= EPSILON and not len(positive)):
                units.to_file(output / "units.gpkg", layer="precincts", index=False)
                blocks[["GEOID20", "UNIQUE_ID", "P0010001"]].to_csv(
                    output / "block_to_unit.csv", index=False)
                report["geographic_pilot_can_run"] = True
                report["output_sha256"] = {name: sha(output / name)
                                            for name in ("units.gpkg", "block_to_unit.csv")}
    (output / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "geometry_failures"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
