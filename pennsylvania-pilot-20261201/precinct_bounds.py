"""Outer-bound enacted seats allowing votes to move anywhere within each source precinct."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import pandas as pd

from prepare_votes import ARCHIVE, FIELDS, TOPO
from preflight import HERE, sha
from run_pilot import DATA


def calculate():
    pins = json.loads((HERE / "paired-inputs/allocation.json").read_text())
    if sha(ARCHIVE) != pins["source_sha256"] or sha(TOPO / "block_to_unit.csv") != pins["topology"]["block_to_unit.csv"]:
        raise ValueError("Source archive or adjusted-block crosswalk changed")
    if sha(DATA) != json.loads((HERE / "run-inputs/starts.json").read_text())["sha256"]:
        raise ValueError("PA graph dataset changed")
    with ZipFile(ARCHIVE) as zip_file, zip_file.open("pa_2024_gen_2020_blocks.csv") as stream:
        blocks = pd.read_csv(stream, usecols=["GEOID20", "COUNTYFP", "PRECINCTID", *FIELDS], dtype={"GEOID20": str})
    source_county = blocks.PRECINCTID.str.split("-:-").str[0]
    counties = sorted(set(source_county) - {"NO PRECINCT ASSIGNMENT"})
    if len(counties) != 67:
        raise ValueError("Unexpected source county labels")
    inside = source_county.map(dict(zip(counties, range(1,134,2)))) == blocks.COUNTYFP
    parts = pd.read_csv(TOPO / "block_to_unit.csv", dtype={"GEOID20": str})
    parts["parent"] = parts.GEOID20.str[:15]
    units = gpd.read_file(DATA, layer="precincts", columns=["UNIQUE_ID","CONG_DIST",*FIELDS], ignore_geometry=True)
    locations = parts.merge(blocks.loc[inside, ["GEOID20","PRECINCTID"]], left_on="parent", right_on="GEOID20",
                            validate="many_to_one").merge(units[["UNIQUE_ID","CONG_DIST"]], validate="many_to_one")
    supports = locations.groupby("PRECINCTID").CONG_DIST.agg(frozenset)
    totals = blocks.groupby("PRECINCTID")[FIELDS].sum()
    totals = totals.loc[totals.sum(axis=1) > 0]
    if not totals.index.isin(supports.index).all():
        raise ValueError("Positive precinct has no admissible block in its home county")
    supports = supports.loc[totals.index]
    modeled = units.groupby("CONG_DIST")[FIELDS].sum()
    results = {}
    for contest, (dem, rep) in zip(("President","US Senate"), (FIELDS[:2],FIELDS[2:])):
        margins = []
        for district in modeled.index:
            certain = supports.map(lambda labels: labels == {district})
            shared = supports.map(lambda labels: district in labels and len(labels) > 1)
            base = int((totals.loc[certain,dem] - totals.loc[certain,rep]).sum())
            low = base - int(totals.loc[shared,rep].sum())
            high = base + int(totals.loc[shared,dem].sum())
            point = int(modeled.loc[district,dem] - modeled.loc[district,rep])
            if not low <= point <= high:
                raise ValueError("Modeled margin outside precinct bounds")
            margins.append(dict(district=int(district), minimum_margin=low, modeled_margin=point, maximum_margin=high))
        results[contest] = {"minimum_seats_outer_bound": sum(m["minimum_margin"] > 0 for m in margins),
                            "modeled_seats": sum(m["modeled_margin"] > 0 for m in margins),
                            "maximum_seats_outer_bound": sum(m["maximum_margin"] > 0 for m in margins),
                            "districts": margins}
    return {"plan":"Carter", "source_sha256":sha(ARCHIVE), "dataset_sha256":sha(DATA),
            "positive_source_precincts":len(supports),"positive_precincts_crossing_districts":int(supports.map(len).gt(1).sum()),
            "assumptions":"Within each RDH precinct and its source county, each candidate's votes may be allocated arbitrarily to any represented district. No turnout or block capacity bound. District extrema may not be jointly attainable.",
            "contests":results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = calculate()
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
