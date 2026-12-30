"""Gate, run one chain to its next checkpoint, or audit one state/tier."""
import argparse
import csv
import fcntl
from functools import partial
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import pickle
import random
import subprocess
import sys
from tempfile import TemporaryDirectory

import arviz as az
import networkx as nx
import numpy as np
import pandas as pd
from gerrychain import Partition
from gerrychain.proposals import recom
from gerrychain.tree import bipartition_tree, recursive_tree_part
from tree_candidate import SparseTree

from protocol import HERE, P, Inputs, reconcile_votes, decide, passing, digest, metrics, schedule


def dump(path, obj):
    path.write_text(json.dumps(obj, sort_keys=True, indent=2, allow_nan=False)+"\n")


def read(path):
    return json.loads(path.read_text())


def seed(state, tier, chain):
    key = f"{P['seed_base']}:{state}:{tier}:{chain}"
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8],"big")


def runtime_identity():
    release = read(HERE/"release.json")
    if release["version"] != P["version"] or any(digest(HERE/name)!=pin for name,pin in release["files"].items()):
        raise ValueError("Protocol implementation differs from version seal")
    expected = dict(line.split("==") for line in (HERE/"requirements.txt").read_text().splitlines())
    names = expected.keys()
    versions = {p:importlib.metadata.version(p) for p in names}
    if versions != expected or sys.version_info[:3] != (3,12,16):
        raise ValueError("Pinned Python 3.12.16 and dependency versions required")
    if versions["gerrychain"] != P["gerrychain"] or os.environ.get("PYTHONHASHSEED") != "0":
        raise ValueError("Pinned GerryChain and PYTHONHASHSEED=0 required")
    return {"protocol":P,
            "protocol_sha256":digest(HERE/"protocol.json"),"release_sha256":digest(HERE/"release.json"),"versions":versions,"python":sys.version,
            "code":{p:h for p,h in release["files"].items() if p.endswith(".py")}}


def identity(config, inputs):
    return {**runtime_identity(),"config":read(config),"config_sha256":digest(config),"inputs":inputs.hashes}


def chain_start(data, tier, chain):
    refs = list(data.refs.values())
    if chain < P["reference_start_chains"] and "compactness-roster.csv" not in data.hashes:
        labels = refs[chain % len(refs)]
        if data.feasible(labels,tier) and all(nx.is_connected(data.graph.subgraph(np.flatnonzero(labels==j))) for j in range(data.k)):
            return labels
    for _ in range(P["start_attempt_limit"]):
        assignment = recursive_tree_part(data.graph,list(range(data.k)),data.ideal,"population",P["epsilon"],
                                         node_repeats=P["node_repeats"])
        labels = np.array([assignment[i] for i in range(len(data.ids))])
        if data.feasible(labels,tier):
            return labels
    raise ValueError("No feasible start within the fixed initialization budget")


def segments(folder, end, ident):
    parent = None
    for step in range(P["plan_interval"],end+1,P["plan_interval"]):
        part = folder / f"{step:08d}"
        rec = read(part/"receipt.json")
        if (rec["end"] != step or rec["parent"] != parent or rec["identity"] != ident
                or any(digest(part / n) != h for n,h in rec["files"].items())):
            raise ValueError(f"Invalid chain lineage at {part}")
        parent = digest(part/"receipt.json")
        yield part, parent


def history(root):
    result = []
    for end in schedule():
        folder = root/"audits"/f"{end:08d}"
        if not folder.exists():
            break
        receipt = read(folder/"decision.json")
        if digest(folder/"diagnostics.csv") != receipt["diagnostics_sha256"]:
            raise ValueError("Changed diagnostics")
        frame = pd.read_csv(folder/"diagnostics.csv",float_precision="round_trip").set_index("metric")
        result.append((end, frame))
        if decide(result)[0] in ("stalled","did not converge","frozen"):
            break
    return result


def run_chain(root, data, ident, tier, chain, goal, mark=None):
    folder = root/f"chain-{chain}"
    folder.mkdir(exist_ok=True)
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        rng_seed = seed(data.cfg["state"],tier,chain)
        lineage = {"run":ident,"tier":tier,"chain":chain,"seed":rng_seed}
        ends = sorted(int(p.name) for p in folder.iterdir() if p.name.isdigit())
        pos = ends[-1] if ends else 0
        if pos > goal:
            raise ValueError("Chain beyond requested audit")
        parent = None
        for part,parent in segments(folder,pos,lineage):
            pass
        if pos:
            with (part/"state.pkl").open("rb") as stream:
                labels, state = pickle.load(stream)
            random.setstate(state)
        else:
            random.seed(rng_seed)
            labels = chain_start(data,tier,chain)
        data.audit_assignment(labels)
        if mark: mark("startup",pos)
        method = partial(bipartition_tree, spanning_tree_fn=SparseTree())
        for start in range(pos,goal,P["plan_interval"]):
            end = start+P["plan_interval"]
            with TemporaryDirectory(dir=folder) as tmp:
                stage = Path(tmp)/"segment"
                stage.mkdir()
                with (stage/"trace.csv").open("w",newline="") as trace, (stage/"deltas.jsonl").open("w") as delta:
                    writer = csv.DictWriter(trace,fieldnames=["step","accepted","moved",*metrics()])
                    writer.writeheader()
                    for step in range(start+1,end+1):
                        # Canonical parent construction makes segment boundaries invisible to the RNG.
                        if step == 1:
                            accepted = moved = False
                            changes = dict(enumerate(map(int,labels)))
                        else:
                            partition = Partition(data.graph,dict(enumerate(map(int,labels))))
                            proposed = recom(partition,"population",data.ideal,P["epsilon"],P["node_repeats"],method=method)
                            candidate = np.array([proposed.assignment[i] for i in range(len(labels))])
                            accepted = data.tier_feasible(candidate,tier)
                            changes = {int(i):int(candidate[i]) for i in np.flatnonzero(candidate!=labels)} if accepted else {}
                            moved = bool(changes) and len(np.unique(labels*data.k+candidate)) > data.k
                            if accepted:
                                labels = candidate
                        if mark: mark("proposal_and_feasibility",step)
                        scores = data.score(labels)
                        if mark: mark("scoring",step)
                        delta.write(json.dumps(changes,separators=(",",":"))+"\n")
                        writer.writerow(dict(step=step,accepted=int(accepted),moved=int(moved),**scores))
                        if mark: mark("logging",step)
                data.audit_assignment(labels)
                with (stage/"state.pkl").open("xb") as stream:
                    pickle.dump((labels,random.getstate()),stream)
                dump(stage/"receipt.json",{"identity":lineage,"end":end,"parent":parent,
                     "files":{p.name:digest(p) for p in stage.iterdir()}})
                dest = folder/f"{end:08d}"
                stage.rename(dest)
                parent = digest(dest/"receipt.json")
            if mark: mark("commit",end)


def classification(samples):
    if not np.isfinite(samples).all():
        return "invalid"
    if np.all(samples == samples[0,0]):
        return "degenerate"
    if np.all(samples == samples[:, :1]):
        return "stuck"
    return "varying"


def diagnose(samples):
    if not np.isfinite(samples).all() or np.ptp(samples)==0:
        return [np.nan]*3
    return [float(az.rhat(samples,method="rank")),float(az.ess(samples,method="bulk")),
            float(az.ess(samples,method="tail",prob=tuple(P["tail_probabilities"])))]


def describe_chains(frames, failing):
    rows = []
    for metric in failing:
        samples = np.stack([f[metric] for f in frames])
        full = diagnose(samples)[0]
        for i,values in enumerate(samples):
            omission = diagnose(np.delete(samples,i,axis=0))[0]
            rows.append(dict(chain=i,metric=metric,mean=values.mean(),sd=values.std(),
                             minimum=min(values),maximum=max(values),rhat_without_chain=omission,
                             rhat_drop=full-omission))
    return pd.DataFrame(rows)


def audit(root, data, ident, tier, end, prior):
    frames, heads, seeds = [],[],[]
    for i in range(P["chains"]):
        rng_seed = seed(data.cfg["state"],tier,i)
        seeds.append(rng_seed)
        lineage = {"run":ident,"tier":tier,"chain":i,"seed":rng_seed}
        chunks = []
        for part,head in segments(root/f"chain-{i}",end,lineage):
            chunks.append(pd.read_csv(part/"trace.csv",float_precision="round_trip"))
        df = pd.concat(chunks,ignore_index=True)
        if df.step.tolist() != list(range(1,end+1)):
            raise ValueError("Missing or duplicated trace states")
        frames.append(df.iloc[P["burn_in"]:])
        heads.append(head)
    rows = []
    for metric in metrics():
        samples = np.stack([df[metric] for df in frames])
        kind = classification(samples)
        stats = diagnose(samples) if kind=="varying" else [np.nan]*3
        rows.append([*stats,kind,float(samples[0,0]) if kind=="degenerate" else None])
    table = pd.DataFrame(rows,index=pd.Index(metrics(),name="metric"),
                         columns=["rhat","bulk_ess","tail_ess","classification","constant_value"])
    status,count,slow = decide(prior+[(end,table)])
    table["pass"] = passing(table)
    for name in ("bulk_ess","tail_ess"):
        table[name+"_change"] = table[name]-prior[-1][1][name] if prior else np.nan
    table["ess_decline"] = table.bulk_ess_change.lt(0) | table.tail_ess_change.lt(0)
    dest = root/"audits"/f"{end:08d}"
    dest.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/"audit"
        stage.mkdir()
        table.to_csv(stage/"diagnostics.csv")
        rec = {"state":data.cfg["state"],"tier":tier,"steps":end,"status":status,"pass_count":count,
               "projected_stall_criteria":slow,"resume_guarantee":P["resume_guarantee"],"chain_heads":heads,"diagnostics_sha256":digest(stage/"diagnostics.csv"),
               "seeds":seeds,"reference_population_deviation":data.deviations}
        if status in ("stalled","did not converge"):
            failed = sorted(set(table.index[~table["pass"]]) | {m for m,_ in slow})
            if status == "did not converge":
                failed = metrics()
            for i,frame in enumerate(frames):
                frame[["step","accepted","moved",*failed]].to_csv(stage/f"chain-{i}.csv",index=False)
            rec["acceptance_per_chain"] = [f.accepted.mean() for f in frames]
            rec["movement_per_chain"] = [f.moved.mean() for f in frames]
            summary = describe_chains(frames,failed)
            summary.to_csv(stage/"chain_influence.csv",index=False)
            rec["largest_rhat_drop_chain_by_metric"] = {m:int(g.loc[g.rhat_drop.idxmax(),"chain"])
                for m,g in summary.groupby("metric") if g.rhat_drop.notna().any()} if failed else {}
        if status == "frozen":
            commit = subprocess.check_output(["git","-C",str(HERE),"rev-parse","HEAD"],text=True).strip()
            for name in (*ident["code"],"requirements.txt","release.json","protocol.json",f"states/{data.cfg['state']}.json"):
                tracked = subprocess.check_output(["git","-C",str(HERE),"show",f"HEAD:./{name}"])
                if tracked != (HERE/name).read_bytes():
                    raise ValueError(f"Freeze requires committed matching source: {name}")
            dump(stage/"manifest.json",{**rec,**ident,"git_commit":commit,"diagnostics":json.loads(table.reset_index().to_json(orient="records",double_precision=15)),
                 "confirming_previous_audit_sha256":digest(root/"audits"/f"{prior[-1][0]:08d}"/"decision.json")})
        dump(stage/"decision.json",rec)
        stage.rename(dest)
    return rec


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("gate","worker","audit"))
    p.add_argument("state"); p.add_argument("tier",choices=P["tiers"])
    p.add_argument("data",type=Path); p.add_argument("output",type=Path)
    p.add_argument("--chain",type=int,choices=range(P["chains"]))
    p.add_argument("--end",type=int,choices=schedule())
    args = p.parse_args()
    config = HERE/"states"/(args.state+".json")
    from gate_checks import inspect
    cfg = read(config)
    checks = inspect(cfg,args.data/args.state)
    try:
        runtime_identity()
        checks["runtime"]={"status":"pass"}
    except (ValueError,OSError,importlib.metadata.PackageNotFoundError) as exc:
        checks["runtime"]={"status":"fail","reason":str(exc)}
    if any(check["status"]!="pass" for check in checks.values()):
        print(json.dumps({"state":args.state,"enrollment":"blocked","checks":checks},indent=2),file=sys.stderr)
        raise SystemExit(1)
    if args.action != 'gate' and args.tier in ('compactness','counties'):
        from locked_method import cli
        return cli(args)
    data = Inputs(cfg,args.data/args.state)
    ident = identity(config,data)
    def record_adjustments(folder):
        import geopandas as gpd
        bundle=args.data/args.state
        units=gpd.read_file(bundle/cfg["units"],layer="units").set_index("unit_id")
        ledger=folder/"block-adjustments.csv.gz"
        reconcile_votes(cfg,read(bundle/"controls.json"),units,bundle,ledger)
        return {"file":ledger.name,"sha256":digest(ledger)}
    if args.action=="gate":
        folder=args.output/P["version"]/args.state/"enrollment"/data.hashes["controls.json"]
        folder.mkdir(parents=True,exist_ok=True)
        adjustments=record_adjustments(folder)
        print(json.dumps({"adjustments":adjustments,"checks":checks,"identity":ident,"reconciliation":data.reconciliation,"reference_warnings":data.reference_warnings,"maximum_population_deviation":data.deviations,
              "compactness_floor":data.pp_floor,"county_cap":data.split_cap},indent=2))
        return
    root = args.output/P["version"]/args.state/args.tier
    root.mkdir(exist_ok=True,parents=True)
    with (root/"gate.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        receipt = root/"identity.json"
        if receipt.exists() and read(receipt)!=ident:
            raise ValueError("Configuration, sources or runtime differ from committed run")
        if not receipt.exists():
            adjustments=record_adjustments(root)
            dump(root/"gate.json",{"adjustments":adjustments,"reconciliation":data.reconciliation,"population_deviations":data.deviations,"pp_floor":data.pp_floor,"county_cap":data.split_cap})
            dump(receipt,ident)
    with (root/"wave.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX if args.action=="audit" else fcntl.LOCK_SH)
        prior = history(root)
        if prior and decide(prior)[0] in ("stalled","did not converge","frozen"):
            print(decide(prior)[0]); return
        if args.end != schedule()[len(prior)]:
            raise ValueError("Requested wave does not follow last committed audit")
        if args.action=="worker":
            if sys.platform=="darwin":
                from mac_sweep import priority
                priority()
            if args.chain is None:
                p.error("worker requires --chain")
            run_chain(root,data,ident,args.tier,args.chain,args.end)
        else:
            print(audit(root,data,ident,args.tier,args.end,prior)["status"])


if __name__ == "__main__":
    main()
