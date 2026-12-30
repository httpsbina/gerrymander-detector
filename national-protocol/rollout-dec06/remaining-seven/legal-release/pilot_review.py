"""Audit raw pilot data against independently available controls before preparation of units."""
import json
from zipfile import ZipFile
from pathlib import Path

import pandas as pd
import pyogrio

from pilot_votes import HERE, RAW, STATES
from protocol import P, digest
from gate_checks import inspect
from pilot_votes import votes2024
from vote_reconciliation import reconcile, write_adjustments

CONTROL = RAW/"controls"
FIELDS = ["G20PREDBID","G20PRERTRU","G24PREDHAR","G24PRERTRU"]


def official(state):
    counties = pd.read_csv(CONTROL/"county2020.txt",sep="|",encoding="latin1",dtype=str)
    counties = counties[counties.STATE==state].copy()
    counties["county"] = counties.STATEFP+counties.COUNTYFP
    result = pd.DataFrame(index=pd.Index(counties.county,name="county"))
    if state=="NC":
        names = counties.set_index(counties.COUNTYNAME.str.removesuffix(" County").str.upper()).county
        for year,date in enumerate(("20201103","20241105")):
            rows = pd.read_csv(CONTROL/f"results_pct_{date}.zip",sep="\t",encoding="latin1",low_memory=False)
            rows = rows[rows["Contest Name"].str.contains("PRESIDENT") & rows["Choice Party"].isin(["DEM","REP"])].copy()
            rows["county"] = rows.County.map(names)
            assert rows.county.notna().all()
            counts = rows.groupby(["county","Choice Party"])["Total Votes"].sum().unstack()
            result[FIELDS[2*year:2*year+2]] = counts[["DEM","REP"]]
    if state=="RI":
        towns = pd.read_csv(CONTROL/"ri_cousub.txt",sep="|",dtype=str)
        towns["slug"] = towns.COUSUBNAME.str.replace(r" (city|town)$","",regex=True).str.lower().str.replace(" ","_")
        for year,cols in zip((2020,2024),(FIELDS[:2],FIELDS[2:])):
            records=[]
            for p in sorted(CONTROL.glob(f"ri{year}_*.json")):
                slug=p.stem.split("_",1)[1]
                county,=towns.loc[towns.slug==slug,"COUNTYFP"]
                data=json.loads(p.read_text())
                race,=[r for r in data["contests"] if "presidential elector" in r["name"].lower()]
                candidates={c["party_code"]:int(c["votes"]) for c in race["candidates"]}
                records.append(["44"+county,candidates["DEM"],candidates["REP"]])
            assert len(records)==39
            result[cols]=pd.DataFrame(records,columns=["county",*cols]).groupby("county").sum()
    if state=="AL":
        names=counties.set_index(counties.COUNTYNAME.str.removesuffix(" County")).county
        canvass=pd.read_csv(HERE/"control-transcriptions/al20.csv",dtype={"county":str}).set_index("county")
        result[FIELDS[:2]]=canvass[FIELDS[:2]]
        transcribed=pd.read_csv(HERE/"control-transcriptions/al24.csv")
        result[FIELDS[2:]]=transcribed.set_index(transcribed.name.map(names))[FIELDS[2:]]
    if state=="PA":
        counts=pd.read_csv(HERE.parent/"pennsylvania-pilot-20261201/paired-inputs/county_controls.csv",dtype={"COUNTYFP":str})
        result[FIELDS[2:]]=counts.set_index("42"+counts.COUNTYFP.str.zfill(3))[FIELDS[2:]]
    bundle=HERE/"pilot-data"/state
    if (bundle/"controls.json").is_file():
        contract=json.loads((bundle/"controls.json").read_text())
        evidence=contract.get("sources",{}).get("county_returns",{})
        name=evidence.get("file")
        if name and name in contract["files"] and evidence["url"].startswith("https://") and digest(bundle/name)==contract["files"][name]:
            reviewed=pd.read_csv(bundle/name,dtype={"county":str}).set_index("county",verify_integrity=True)
            if set(reviewed.index)!=set(result.index):
                raise ValueError(f"{state} reviewed county roster differs from Census")
            for field,key in zip(FIELDS,("pres2020_D","pres2020_R","pres2024_D","pres2024_R")):
                if key in reviewed:result[field]=reviewed[key]
    return result


def review_state(state,fips,geographic_checks):
    folder=RAW/state
    b=pd.read_csv(folder/"block_votes.csv.gz",dtype={"GEOID20":str}).set_index("GEOID20")
    raw=json.loads((folder/"vote_gate.json").read_text())
    assert digest(folder/"block_votes.csv.gz")==raw["block_votes_sha256"]
    b["county"]=b.index.str[:5]
    b["population"]=float("nan")
    if state in ("AL","RI"):
        census=pyogrio.read_dataframe(CONTROL/f"tl_2024_{fips}_tabblock20.zip",read_geometry=False,
                                      columns=["GEOID20","POP20"]).set_index("GEOID20",verify_integrity=True)
        assert set(census.index)==set(b.index)
        b["population"]=census.POP20
    controls=official(state)
    targets={field:raw["totals"][field]["certified"] for field in FIELDS}
    corrected,log=reconcile(b, controls, targets,P["vote_gate"],FIELDS)
    # This screening table is diagnostic. It is never an input to the sampler.
    flags=log["flags"]
    county_rows=pd.DataFrame(log["factors"])
    if not county_rows.empty:
        county_rows.to_csv(folder/"county_screen.csv",index=False)
    source={}
    if state=="RI":
        for year,cs in zip((2020,2024),(FIELDS[:2],FIELDS[2:])):
            with ZipFile(CONTROL/f"rigen{year}l.zip") as z:
                name,=[n for n in z.namelist() if "/" not in n and not n.endswith("/")]
                lines=z.read(name).decode("latin1").splitlines()
            fed=[line for line in lines if "Federal Precinct #" in line and "Presidential Electors For:" in line]
            for col,party in zip(cs,("DEM","REP")):
                subtotal=sum(int(line[11:17]) for line in fed if line[101:104]==party)
                source[col+"_federal"]=subtotal
    if state=="PA":
        vest=pyogrio.read_dataframe(CONTROL/"vest_pa_2020_v45.zip",read_geometry=False,columns=FIELDS[:2])
        source["vest_v45_totals"]=vest.sum().astype(int).to_dict()
        bulk=pd.read_csv(CONTROL/"pa2020.txt",header=None,encoding="latin1",usecols=[8,11,15])
        bulk=bulk[bulk[8]=="USP"].groupby(11)[15].sum()
        source["official_bulk_precinct_minus_certified"]={field:int(bulk[key])-targets[field]
                                    for field,key in zip(FIELDS[:2],("BIDEN","TRUMP"))}
        source["vest_raw_minus_certified"]={c:int(vest[c].sum())-targets[c] for c in FIELDS[:2]}
    if state=="NC":
        with ZipFile(votes2024("NC")) as z:
            csv,=[n for n in z.namelist() if n.endswith(".csv")]
            precincts=pd.read_csv(z.open(csv),usecols=["PRECINCTID"]).PRECINCTID.unique()
        for county in ("BLADEN","HALIFAX"):
            src=pd.read_csv(CONTROL/(county+"_PRECINCT_SORT.txt"),sep="\t",encoding="latin1")
            pres=src[src.contest_title.str.contains("PRESIDENT") & src.candidate_party_lbl.isin(["DEM","REP"])]
            match=(county+"-:-"+pres.precinct_code).isin(precincts)
            source[county]={k:v.groupby("candidate_party_lbl").vote_ct.sum().to_dict()
                           for k,v in (("sorted_total",pres),("sorted_codes_absent_from_blocks",pres[~match]))}
    source_files=list(CONTROL.glob({"RI":"ri*","NC":"results_pct_*","AL":"al*.pdf","PA":"vest_pa_2020_v45.zip","TX":"__none__"}[state]))
    source_files.append(CONTROL/"county2020.txt")
    if state in ("AL","RI"):source_files.append(CONTROL/f"tl_2024_{fips}_tabblock20.zip")
    if state=="AL":source_files.extend(sorted((HERE/"control-transcriptions").glob("al*.csv")))
    if state=="NC":source_files.extend([CONTROL/"nc_precinct_readme.txt",*CONTROL.glob("*_PRECINCT_SORT.txt")])
    if state=="PA":source_files.extend([HERE.parent/"pennsylvania-pilot-20261201/paired-inputs/county_controls.csv",CONTROL/"pa2020.txt"])
    source["input_sha256"]={p.name:digest(p) for p in source_files}
    pins=json.loads((HERE/"control-transcriptions/source-manifest.json").read_text())
    flags.extend(f"{p.name}: public source digest changed" for p in source_files
                 if p.name in pins and source["input_sha256"][p.name]!=pins[p.name]["sha256"])
    if not flags:
        controls.to_csv(folder/"county_returns.csv")
        corrected.to_csv(folder/"county_adjusted_votes.csv.gz",index_label="GEOID20",
                         compression={"method":"gzip","mtime":0})
        write_adjustments(folder/"block-adjustments.csv.gz",b,corrected)

    report=dict(protocol=P["version"],raw_sha256=raw["block_votes_sha256"],source=source,
                zero_fills=log["zero_fills"],flags=flags,geography="see production_checks",
                enrollment="blocked" if flags or any(v["status"]!="pass" for v in geographic_checks.values()) else "ready for campaign gate",statewide_raw_percent={c:100*raw["totals"][c]["difference"]/targets[c] for c in FIELDS})
    report["production_checks"]=geographic_checks
    if not flags:
        report["derived_sha256"]={p:digest(folder/p) for p in ("block-adjustments.csv.gz","county_returns.csv","county_adjusted_votes.csv.gz")}
    return report


def main():
    for state,fips in STATES.items():
        folder=RAW/state
        checks=inspect(json.loads((HERE/"states"/(state+".json")).read_text()),HERE/"pilot-data"/state)
        try:
            report=review_state(state,fips,checks)
        except (AssertionError,OSError,ValueError,KeyError,RuntimeError) as exc:
            report=dict(protocol=P["version"],enrollment="blocked",production_checks=checks,
                        flags=[f"Pilot source screen incomplete: {type(exc).__name__}: {exc}"])
        folder.mkdir(exist_ok=True)
        (folder/"county_review.json").write_text(json.dumps(report,indent=2)+"\n")
        print(state,report["flags"],flush=True)


if __name__=="__main__":main()
