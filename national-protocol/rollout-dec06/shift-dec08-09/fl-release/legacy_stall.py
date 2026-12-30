"""Produce a read-only stall review for the two pre-protocol campaigns."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import geopandas as gpd
import pandas as pd

from campaign import describe_chains, dump
from protocol import HERE, digest

PROJECT = HERE.parent


def report(state, end, out):
    frames, acceptance, sources = {}, {}, {}
    if state == "TX":
        base = PROJECT/"refined-ensemble-20261125"
        sys.path.insert(0,str(base))
        from diagnose import check_chain, ELECTIONS
        from run import COHORTS, pinned
        cols = [x for v in ELECTIONS.values() for x in v]
        data = gpd.read_file(pinned()["candidate_path"],layer="precincts",ignore_geometry=True)[cols].to_numpy()
        audit = base/"campaign/diagnostics/counties"/f"{end:08d}.json"
        official = json.loads(audit.read_text())["cohort_metrics"]
        fail = {m for group in official.values() for m,v in group.items() if v["screening_flags"] or not v["all_finite"]}
        for group,(_,seeds) in COHORTS.items():
            for seed in seeds:
                chain = base/"campaign/counties"/group/str(seed)
                attempts = rejected = 0
                with TemporaryDirectory() as tmp:
                    for part in sorted(chain.glob("segment-*")):
                        receipt = json.loads((part/"segment.json").read_text())
                        if receipt["end"] > end: break
                        (Path(tmp)/part.name).symlink_to(part,target_is_directory=True)
                        attempts += receipt["valid_proposals"]
                        rejected += receipt.get("policy_rejections",0)
                    trace,values = check_chain(Path(tmp),end,data)
                acceptance[seed] = dict(valid_proposals=attempts, rejected=rejected, acceptance=1-rejected/attempts)
                frames[seed] = pd.DataFrame({"step":trace.step.iloc[500:].to_numpy()}).set_index("step")
                for m in sorted(fail):
                    series = values[m]
                    steps = frames[seed].index if len(series)==len(frames[seed]) else range(599,end,100)
                    frames[seed][m] = pd.Series(series,index=steps)
    else:
        base = PROJECT/"pennsylvania-pilot-20261201"
        sys.path.insert(0,str(base))
        from freeze_paired import paired_draws
        from run_pilot import JOBS
        audit = base/"campaign/diagnostics"/f"{end:08d}.json"
        obj = json.loads(audit.read_text())
        pins = {k:obj[k] for k in ("dataset_sha256","runner_sha256")}
        key = hashlib.sha256(json.dumps({**obj["measurement_sources"],**pins},sort_keys=True).encode()).hexdigest()
        draws = paired_draws(end,base/"campaign/scored"/key)
        fail = {r["metric"] for r in obj["rows"] if not r["passed"]}
        for group,seed,_ in JOBS:
            folder = base/"campaign"/group/str(seed)
            traces = []
            for p in sorted(folder.glob("segment-*")):
                if int(p.name.split("-")[-1]) > end: break
                traces.append(pd.read_csv(next((p/"traces").glob("*.csv"))))
            trace = pd.concat(traces,ignore_index=True).set_index("step")
            if trace.index.tolist()!=list(range(end)): raise ValueError("Incomplete PA trace")
            paired = draws[draws.seed==seed].set_index("step")
            kept = trace.iloc[500:]
            frames[seed] = pd.DataFrame(index=kept.index)
            for m in sorted(fail): frames[seed][m] = kept[m] if m in kept else paired[m]
            acceptance[seed] = {"policy_acceptance_given_valid_proposal":1.0,
                                "movement":float((trace.plan_hash.iloc[1:].to_numpy()!=trace.plan_hash.iloc[:-1].to_numpy()).mean())}
    seeds = list(frames)
    sources["official_audit"] = digest(audit)
    blocks = []
    for m in sorted(fail):
        block = describe_chains([f[[m]].dropna() for f in frames.values()],[m])
        block["seed"] = block.chain.map(dict(enumerate(seeds)))
        blocks.append(block)
    table = pd.concat(blocks,ignore_index=True)
    out.mkdir()
    table.to_csv(out/"chain_influence.csv",index=False)
    for s,frame in frames.items():
        frame.to_csv(out/f"trace-{s}.csv.gz",compression="gzip")
    leaders = {m:int(g.loc[g.rhat_drop.idxmax(),"seed"]) for m,g in table.groupby("metric") if g.rhat_drop.notna().any()}
    dump(out/"review.json",dict(state=state,legacy_boundary=end,sources=sources,acceptance=acceptance,
        largest_rhat_drop_seed_by_statistic=leaders,scope="descriptive leave-one-out influence; every chain retained"))
    

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("state",choices=["TX","PA"]);p.add_argument("end",type=int);p.add_argument("output",type=Path)
    a=p.parse_args();report(a.state,a.end,a.output)
