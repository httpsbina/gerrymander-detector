"""Audit official Pennsylvania inputs for a paired districting pilot."""

import argparse
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pandas as pd
import pyogrio


HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
CANDIDATES = {
    "2024C0932": ("USP", "DEM", "HARRIS", "G24PREDHAR", 3423042),
    "2024C0271": ("USP", "REP", "TRUMP", "G24PRERTRU", 3543308),
    "2024C0545": ("USS", "DEM", "CASEY", "G24USSDCAS", 3384180),
    "2024C0018": ("USS", "REP", "MCCORMICK", "G24USSRMCC", 3399295),
}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_assignments(path, header):
    # The LRC link ends in .csv, but the official payload is an Excel workbook.
    with ZipFile(path) as book:
        dictionary = ET.fromstring(book.read("xl/sharedStrings.xml"))
        strings = ["".join(node.itertext()) for node in dictionary]
        with book.open("xl/worksheets/sheet1.xml") as stream:
            rows = []
            parsed = ET.iterparse(stream, events=("start", "end"))
            sheet_data = next(node for event, node in parsed
                              if event == "start" and node.tag == NS + "sheetData")
            for event, node in parsed:
                if event != "end" or node.tag != NS + "row":
                    continue
                cells = [
                    strings[int(cell.findtext(NS + "v"))] if cell.get("t") == "s"
                    else cell.findtext(NS + "v") for cell in node
                ]
                if len(cells) != 2:
                    raise ValueError(f"Unexpected assignment row in {path}")
                rows.append(cells)
                sheet_data.remove(node)
    if rows[0] != header:
        raise ValueError(f"Unexpected assignment header in {path}")
    frame = pd.DataFrame(rows[1:], columns=["GEOID20", "CONG_DIST"])
    if (not frame.GEOID20.is_unique or not frame.GEOID20.str.fullmatch(r"42\d{13}[A-Z]?").all()
            or set(frame.CONG_DIST.astype(int)) != set(range(1, 18))):
        raise ValueError(f"Invalid assignment coverage in {path}")
    return frame.astype({"CONG_DIST": int})


def reconcile_ids(geography, assignment, population):
    merged = geography.merge(assignment, on="GEOID20", how="outer",
                             validate="one_to_one", indicator=True)
    if not merged["_merge"].eq("both").all():
        raise ValueError(f"Assignment and geography IDs differ: {merged['_merge'].value_counts().to_dict()}")
    if (merged[population].isna().any() or (merged[population] < 0).any()
            or not merged[population].astype(int).eq(merged[population]).all()):
        raise ValueError("Invalid population")
    return merged.drop(columns="_merge")


def read_election_controls(path):
    totals, counties, precincts = defaultdict(int), defaultdict(set), defaultdict(set)
    with path.open(encoding="latin-1", newline="") as stream:
        for row in csv.reader(stream):
            if len(row) != 37:
                raise ValueError("Unexpected precinct returns row width")
            if row[10] not in CANDIDATES:
                continue
            office, party, surname, field, _ = CANDIDATES[row[10]]
            if row[:2] != ["2024", "G"] or row[8:10] != [office, party] or row[11] != surname:
                raise ValueError("Unexpected candidate identity")
            count = int(row[15])
            if count < 0:
                raise ValueError("Negative precinct returns")
            totals[field] += count
            counties[field].add(row[2])
            precincts[field].add(tuple(row[2:4]))
    results = {}
    for _, (_, _, surname, field, certified) in CANDIDATES.items():
        if len(counties[field]) != 67 or not totals[field]:
            raise ValueError(f"Incomplete county coverage for {surname}")
        results[field] = {"candidate": surname, "county_count": len(counties[field]),
                          "county_precinct_keys": len(precincts[field]),
                          "bulk_file_count": totals[field], "certified_count": certified,
                          "bulk_minus_certified": totals[field] - certified}
    return results


def population_summary(table, population):
    sizes = table.groupby("CONG_DIST")[population].sum()
    if set(sizes.index) != set(range(1, 18)) or sizes.sum() != 13002700:
        raise ValueError("State or district population coverage differs")
    return {"rows": len(table), "zero_population_rows": int(table[population].eq(0).sum()),
            "total": int(sizes.sum()), "district_population": {str(k): int(v) for k, v in sizes.items()},
            "maximum_absolute_relative_deviation": float((sizes / sizes.mean() - 1).abs().max())}


def preflight():
    court = read_assignments(INPUTS / "carter-court-blocks.xlsx", ["Block", "DistrictID:1"])
    adjusted = read_assignments(INPUTS / "carter-blocks.csv", ["GEOID20", "DISTRICT"])
    census = pyogrio.read_dataframe(f"zip://{INPUTS / 'pa-2020-blocks.zip'}", read_geometry=False,
                                    columns=["GEOID20", "POP20"])
    official = pyogrio.read_dataframe(f"zip://{INPUTS / 'pa-adjusted-vtd.zip'}!Geography/WP_Blocks.shp",
                                      read_geometry=False, columns=["GEOID20", "P0010001", "FIPS", "VTD"])
    census = reconcile_ids(census, court, "POP20")
    official = reconcile_ids(official, adjusted, "P0010001")
    base = official.GEOID20.str[:15]
    parent = official.assign(parent=base)
    base_counts = parent.groupby("parent").size()
    split = parent[parent.parent.isin(base_counts[base_counts > 1].index)]
    parent_summary = parent.groupby("parent").agg(total=("P0010001", "sum"),
        district=("CONG_DIST", "first"), district_count=("CONG_DIST", "nunique"))
    rollup = census.set_index("GEOID20").join(parent_summary, how="outer", validate="one_to_one")
    if rollup.isna().any().any():
        raise ValueError("Adjusted parent blocks differ from the Census parent IDs")
    result = {
        "stage": "input_preflight", "research_ready": False,
        "federal_census_and_court_assignment": population_summary(census, "POP20"),
        "state_adjusted_geography_and_implemented_assignment": population_summary(official, "P0010001"),
        "split_parent_blocks": int((base_counts > 1).sum()),
        "split_adjusted_rows": len(split),
        "split_parents_with_multiple_implemented_districts": int(parent_summary.district_count.gt(1).sum()),
        "parent_population_mismatches": int(rollup.POP20.ne(rollup.total).sum()),
        "parent_district_mismatches_or_splits": int(
            (rollup.CONG_DIST.ne(rollup.district) | rollup.district_count.gt(1)).sum()),
        "vtd_count": int(official[["FIPS", "VTD"]].drop_duplicates().shape[0]),
        "vtds_split_by_carter": int(official.groupby(["FIPS", "VTD"]).CONG_DIST.nunique().gt(1).sum()),
        "observed_election_controls": read_election_controls(INPUTS / "2024-pa-precinct-returns.txt"),
        "rdh_2024_block_votes_available": (INPUTS / "pa_2024_gen_2020_blocks_csv.zip").is_file(),
        "input_sha256": {name: sha(INPUTS / name) for name in
                         ("carter-court-blocks.xlsx", "carter-blocks.csv", "pa-2020-blocks.zip",
                          "pa-adjusted-vtd.zip", "carter-shapefile.zip", "2024-pa-precinct-returns.txt")},
        "code_sha256": sha(Path(__file__)),
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = preflight()
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
