"""Build a five-state block-vote input and test the necessary statewide enrollment conditions."""
import gzip
import hashlib
import json
from pathlib import Path
import struct
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
RAW=HERE/"pilot-inputs"
STATES={"TX":"48","NC":"37","PA":"42","RI":"44","AL":"01"}


def workbook(path,sheet):
    with ZipFile(path) as book:
        strings=["".join(node.itertext()) for node in ET.fromstring(book.read("xl/sharedStrings.xml"))]
        rows=ET.fromstring(book.read(f"xl/worksheets/sheet{sheet}.xml")).findall(".//{*}row")
        return [{c.get("r").rstrip("0123456789"):strings[int(v.text)] if c.get("t")=="s" else v.text
                 for c in r if (v:=c.find("{*}v")) is not None and v.text} for r in rows]


def controls():
    rows=workbook(RAW/"federalelections2020.xlsx",9)
    result={}
    for state in STATES:
        result[state]={}
        for name in ["Biden","Trump"]:
            values=[int(r["K"]) for r in rows if r.get("D")==state and r.get("G")==name and r.get("K")]
            if len(values)!=1: raise ValueError((state,name,values))
            result[state][name]=values[0]
    rows=workbook(RAW/"2024presgeresults.xlsx",1)
    for state in STATES:
        row,=[r for r in rows if r.get("A")==state]
        for field in ("HARRIS","TRUMP"):
            col,=[c for c,value in rows[0].items() if value==field]
            result[state][field]=int(row[col])
    return result


def read_2020(z):
    name,=[n for n in z.namelist() if n.endswith(".dbf")]
    with z.open(name) as f:
        n,h,width=struct.unpack_from("<IHH",f.read(32),4)
        fields=f.read(h-32)
        layout=[("flag","S1")]
        for i in range(0,len(fields)-31,32):
            key=fields[i:i+11].split(b"\0")[0].decode()
            layout.append((key,f"S{fields[i+16]}"))
        dtype=np.dtype(layout)
        if dtype.itemsize!=width:raise ValueError("DBF record length")
        chunks=[]
        for start in range(0,n,8192):
            arr=np.frombuffer(f.read(width*min(8192,n-start)),dtype=dtype)
            if (arr["flag"]!=b" ").any():raise ValueError("Deleted record")
            chunks.append(pd.DataFrame({k:np.char.strip(arr[k]).astype(str) for k in ("GEOID20","G20PREDBID","G20PRERTRU")}))
        return pd.concat(chunks,ignore_index=True)


def votes2024(state):
    prefix=state.lower()+"_2024_gen_2020_blocks_csv.zip"
    if state=="PA":return HERE.parent/"pennsylvania-pilot-20261201/inputs"/prefix
    if state in ("TX","NC"):
        folder={"TX":"texas","NC":"north_carolina"}[state]
        return HERE.parent/"httpsbina/gerrymander-detector/data/external/rdh/rebuild_2026-11-02"/folder/prefix
    return RAW/prefix


def build(state,cert):
    first=RAW/(state.lower()+"_2020_gen_2020_blocks.zip")
    second=votes2024(state)
    with ZipFile(first) as z:
        if z.testzip():raise ValueError("Damaged 2020 archive")
        a=read_2020(z)
    with ZipFile(second) as z:
        if z.testzip():raise ValueError("Damaged 2024 archive")
        name,=[n for n in z.namelist() if n.lower().endswith(".csv")]
        with z.open(name) as f:b=pd.read_csv(f,usecols=["GEOID20","G24PREDHAR","G24PRERTRU"],dtype=str)
    if STATES[state].startswith("0") and b.GEOID20.str.fullmatch(r"\d{14}").all():
        b["GEOID20"]=b.GEOID20.str.zfill(15)
    for frame in [a,b]:
        if not frame.GEOID20.str.fullmatch(STATES[state]+r"\d{13}").all() or not frame.GEOID20.is_unique:
            raise ValueError("Unexpected block identifiers")
    merged=a.merge(b,on="GEOID20",how="outer",validate="one_to_one",indicator=True).sort_values("GEOID20")
    flags=[]
    if (merged._merge!="both").any():flags.append("Election block inventories differ")
    totals={}
    for col,key in zip(["G20PREDBID","G20PRERTRU","G24PREDHAR","G24PRERTRU"],["Biden","Trump","HARRIS","TRUMP"]):
        values=pd.to_numeric(merged[col],errors="coerce")
        # Report rounding only in summaries. Preserve source precision in the block file.
        if values.isna().any() or values.lt(0).any():flags.append(f"{col} missing or invalid values")
        observed=round(float(values.sum()),8)
        delta=round(observed-cert[key],8)
        frac=int(((values-values.round()).abs()>1e-9).sum())
        totals[col]=dict(observed=observed,certified=cert[key],difference=delta,fractional_blocks=frac,missing_blocks=int(values.isna().sum()))
        if delta:flags.append(f"{col} statewide difference {delta:+g}")
    out=RAW/state;out.mkdir(exist_ok=True)
    merged.to_csv(out/"block_votes.csv.gz",index=False,compression={"method":"gzip","mtime":0})
    def sha(path):
        with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
    report=dict(state=state,rows=len(merged),coverage=merged._merge.value_counts().to_dict(),totals=totals,
                flags=flags,status="blocked" if flags else "statewide screen passed; full county and geography gate pending",
                inputs={p.name:sha(p) for p in [first,second,RAW/"federalelections2020.xlsx",RAW/"2024presgeresults.xlsx"]},
                block_votes_sha256=sha(out/"block_votes.csv.gz"))
    (out/"vote_gate.json").write_text(json.dumps(report,indent=2)+"\n")
    return report


if __name__=="__main__":
    source=controls()
    for state in STATES:
        r=build(state,source[state]); print(state,r["flags"],flush=True)
