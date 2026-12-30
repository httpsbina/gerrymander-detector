"""Create a county- and precinct-preserving derivative of RDH's PA block votes."""
import argparse
import csv
import json
import sqlite3
import xml.etree.ElementTree as ET
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
import pandas as pd

from preflight import CANDIDATES, HERE, INPUTS, sha

FIELDS = [v[3] for v in CANDIDATES.values()]
TOPO = HERE / "validated-topology"
ARCHIVE = INPUTS / "pa_2024_gen_2020_blocks_csv.zip"


def allocate(total, weight):
    # Input order is ascending GEOID, the deterministic tie breaker.
    weights = np.asarray(weight, dtype=np.int64)
    if total == 0:
        return np.zeros(len(weight), dtype=np.int64)
    if not len(weights) or weights.sum() <= 0 or min(weights) < 0:
        raise ValueError("Positive votes require valid allocation weights")
    counts, remainder = np.divmod(int(total) * weights, weights.sum())
    counts[np.argsort(-remainder, kind="stable")[:int(total - counts.sum())]] += 1
    return counts


def county_controls():
    bulk = INPUTS / "2024-pa-precinct-returns.txt"
    counts = pd.DataFrame(0, index=range(1,134,2), columns=FIELDS)
    with bulk.open(encoding="latin-1") as f:
        for r in csv.reader(f):
            if r[10] in CANDIDATES:
                counts.at[2*int(r[2])-1,CANDIDATES[r[10]][3]] += int(r[15])
    workbook = INPUTS / "phila-2024-general-totals.xlsx"
    with ZipFile(workbook) as book:
        strings = ["".join(e.itertext()) for e in ET.fromstring(book.read("xl/sharedStrings.xml"))]
        rows = ET.fromstring(book.read("xl/worksheets/sheet2.xml")).findall(".//{*}row")
        def cells(row):
            return {c.get("r").rstrip("0123456789"):strings[int(c.findtext("{*}v"))]
                    if c.get("t") == "s" else c.findtext("{*}v") for c in row}
        header, last = cells(rows[0]), cells(rows[-1])
        if last["A"] != "COUNTY TOTALS":
            raise ValueError("Philadelphia county summary missing")
        for field, surname in zip(FIELDS, ("HARRIS","TRUMP","CASEY","MCCORMICK")):
            col, = [k for k,v in header.items() if surname in (v or "") and v.startswith(("PRESIDENT AND VICE-PRESIDENT", "UNITED STATES SENATOR"))]
            counts.at[101,field] = int(last[col])
    assert counts.sum().tolist() == [v[4] for v in CANDIDATES.values()]
    return counts


def build(output):
    pins = json.loads((TOPO/"report.json").read_text())["output_sha256"]
    assert all(sha(TOPO/name)==digest for name,digest in pins.items())
    with ZipFile(ARCHIVE) as z, z.open("pa_2024_gen_2020_blocks.csv") as f:
        raw=pd.read_csv(f,usecols=["GEOID20","COUNTYFP","PRECINCTID","VAP_MOD",*FIELDS],
                        dtype={"GEOID20":str}).set_index("GEOID20").sort_index()
    assert raw.index.is_unique and raw.PRECINCTID.notna().all()
    assert (raw.index.str[:2]=="42").all() and (raw.index.str[2:5].astype(int)==raw.COUNTYFP).all()
    assert raw[FIELDS].notna().all().all() and (raw[FIELDS]>=0).all().all()
    data=raw.copy()
    # State county sequence and Census FIPS are both in alphabetical county order.
    names=sorted(set(data.PRECINCTID.str.split("-:-").str[0])-{"NO PRECINCT ASSIGNMENT"})
    assert len(names)==67
    src=data.PRECINCTID.str.split("-:-").str[0].map(dict(zip(names,range(1,134,2))))
    misplaced=data[(src!=data.COUNTYFP) & data[FIELDS].sum(axis=1).gt(0)]
    transfers=[]
    for precinct, affected in misplaced.groupby("PRECINCTID"):
        recipients=data[(data.PRECINCTID==precinct)&(data.COUNTYFP==src)]
        for field in FIELDS:
            votes=int(affected[field].sum())
            data.loc[affected.index,field]=0
            data.loc[recipients.index,field]+=allocate(votes,recipients.VAP_MOD)
        transfers.append({"precinct":precinct,"source_blocks":list(affected.index),
                          "recipients":len(recipients),"votes":affected[FIELDS].sum().to_dict()})
    pd.testing.assert_frame_equal(raw.groupby("PRECINCTID")[FIELDS].sum(),data.groupby("PRECINCTID")[FIELDS].sum())
    controls=county_controls()
    pd.testing.assert_frame_equal(data.groupby("COUNTYFP")[FIELDS].sum(),controls,check_names=False)
    parts=pd.read_csv(TOPO/"block_to_unit.csv",dtype={"GEOID20":str}).sort_values("GEOID20")
    parts["parent"]=parts.GEOID20.str[:15]
    assert set(parts.parent)==set(data.index)
    parts=parts.join(data[FIELDS],on="parent",validate="many_to_one")
    split=parts[parts.parent.duplicated(keep=False)]
    adj=INPUTS/"pa-adjusted-vtd.zip"
    vap=gpd.read_file(f"zip://{adj}!Geography/WP_Blocks.shp",columns=["GEOID20","P0030001"],ignore_geometry=True).set_index("GEOID20")
    for parent,children in split.groupby("parent"):
        weights=vap.loc[children.GEOID20,"P0030001"]
        for field in FIELDS:
            parts.loc[children.index,field]=allocate(data.at[parent,field],weights)
    pd.testing.assert_frame_equal(parts.groupby("parent")[FIELDS].sum(),data[FIELDS],check_names=False)
    units=gpd.read_file(TOPO/"units.gpkg").set_index("UNIQUE_ID").join(parts.groupby("UNIQUE_ID")[FIELDS].sum(),validate="one_to_one")
    county=units.index.str[:3].astype(int)
    pd.testing.assert_frame_equal(units.groupby(county)[FIELDS].sum(),controls,check_names=False)
    if output.exists(): raise FileExistsError(output)
    with TemporaryDirectory(dir=output.parent) as temp:
        from pathlib import Path
        stage=Path(temp)/"inputs"; stage.mkdir()
        gpkg=stage/"precincts.gpkg"
        units.reset_index().to_file(gpkg,layer="precincts",index=False)
        with sqlite3.connect(gpkg) as conn:
            pd.read_csv(TOPO/"rook_edges.csv").to_sql("validated_rook_edges",conn,index=False)
        controls.to_csv(stage/"county_controls.csv",index_label="COUNTYFP")
        report={"source":"Redistricting Data Hub","source_sha256":sha(ARCHIVE),"topology":pins,
                "script_sha256":sha(Path(__file__)),"precinct_transfers":transfers,"counties_verified":len(controls),
                "split_parents":split.parent.nunique(),"preserved_parents":len(data),"dataset_sha256":sha(gpkg),
                "controls_sha256":{n:sha(INPUTS/n) for n in ("2024-pa-precinct-returns.txt","phila-2024-general-totals.xlsx")},
                "method":"Off-county increments by VAP_MOD within source precinct; adjusted children by adjusted voting-age population. Hamilton rounding, GEOID tie break."}
        (stage/"allocation.json").write_text(json.dumps(report,indent=2)+"\n")
        stage.rename(output)


if __name__=="__main__":
    from pathlib import Path
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("output",type=Path)
    build(p.parse_args().output)
