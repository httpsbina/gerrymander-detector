"""Validate source Census block memberships for multipart Texas atoms."""

import argparse
import json
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

from graph_preflight import CACHE
from inputs import ROOT, blocks, checked, sha, sources


def source_blocks(archive, selected):
    """Use the first block shapefile in the audited source archive."""
    with tempfile.TemporaryDirectory(prefix="peak-tx-block-shape-") as folder:
        with ZipFile(archive) as bundle:
            which = next(Path(name).stem for name in bundle.namelist() if name.endswith(".shp"))
            for suffix in (".shp", ".shx", ".dbf", ".cpg", ".prj"):
                with bundle.open(which + suffix) as source, (Path(folder) / (which + suffix)).open("xb") as target:
                    shutil.copyfileobj(source, target, length=16 * 1024 * 1024)
        shape = Path(folder) / (which + ".shp")
        meta = pyogrio.read_dataframe(shape, columns=["GEOID20"], read_geometry=False, fid_as_index=True)
        fids = meta[meta.GEOID20.isin(selected)].index.tolist()
        if len(fids) != len(selected):
            raise ValueError("Target block FIDs do not match source census IDs")
        return pyogrio.read_dataframe(shape, columns=["GEOID20"], fids=fids).to_crs(5070)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    _, _, checksums, models = sources("tx")
    frame, votes = blocks("tx", checksums, models)
    inv = json.loads((CACHE / "inventory.json").read_text())["states"]["tx"]
    geo = gpd.read_file(checked(CACHE / "tx_atoms.gpkg", inv["outputs"]["tx_atoms.gpkg"]), layer="atoms")
    polygons, inverse = shapely.get_parts(geo.geometry.to_numpy(), return_index=True)
    part_groups = pd.Series(np.arange(len(polygons))).groupby(geo.atom.to_numpy()[inverse]).agg(list)
    frame["atom"] = frame.UNIT + "|enacted25-" + frame.DISTRICT_2025.astype(str)
    single = part_groups[part_groups.str.len() == 1].str[0]
    assignments = frame.atom.map(single)
    required = frame.loc[assignments.isna(), ["GEOID20", "atom", "TOTPOP"]].set_index("GEOID20")
    geom_source = next(name for name in inv["inputs"] if name.endswith("_pl2020_b.zip"))
    archive = checked(ROOT / geom_source, inv["inputs"][geom_source])
    geometry = source_blocks(archive, set(required.index))
    if not geometry.is_valid.all() or len(geometry) != len(required):
        raise ValueError("Invalid target block geometries")
    audit = []
    selected = {}
    for row in geometry.itertuples():
        options = np.array(part_groups[required.loc[row.GEOID20, "atom"]])
        parts = shapely.area(shapely.intersection(polygons[options], row.geometry))
        area = row.geometry.area
        if area <= 0 or abs(parts.sum() / area - 1) > 1e-7:
            raise ValueError(f"Block area does not reconcile: {row.GEOID20}")
        valid = parts > area * 1e-9
        if valid.sum() == 1:
            selected[row.GEOID20] = int(options[valid][0])
        else:
            for piece, frac in zip(options[valid], parts[valid] / area):
                audit.append({"GEOID20": row.GEOID20, "polygon_part": int(piece),
                              "area_fraction": float(frac), "population": int(required.loc[row.GEOID20, "TOTPOP"])})
    assignments.loc[assignments.isna()] = frame.loc[assignments.isna(), "GEOID20"].map(selected)
    valid = assignments.notna()
    undecided = frame.loc[~valid]
    unresolved_votes = votes[~valid].sum(axis=0).tolist()
    report = {
        "blocks": len(frame), "parts": len(polygons), "blocks_in_multipart_atoms": len(required),
        "blocks_spanning_multiple_parts": len(undecided),
        "spanning_blocks_population": int(undecided.TOTPOP.sum()),
        "spanning_blocks_modeled_votes": unresolved_votes,
        "offices": [m["office"] for m in models],
        "unresolved_policy": "Census counts remain at block resolution. No allocation was applied to blocks spanning disjoint parts.",
        "block_geometry_sha256": inv["inputs"][geom_source], "scorer_sha256": sha(__file__),
    }
    args.output.mkdir()
    pd.DataFrame({"GEOID20": frame.GEOID20, "polygon_part": assignments.astype("Int64")}).to_csv(
        args.output / "block_part_assignments.csv", index=False)
    pd.DataFrame(audit, columns=["GEOID20", "polygon_part", "area_fraction", "population"]).to_csv(
        args.output / "spanning_blocks.csv", index=False)
    report["output_sha256"] = {p.name: sha(p) for p in args.output.iterdir()}
    (args.output / "provenance.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
