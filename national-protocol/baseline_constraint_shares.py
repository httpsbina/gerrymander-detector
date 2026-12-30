"""Count marginal tier eligibility on retained, equally long production chains."""
import csv
import json
from pathlib import Path
import pickle

import numpy as np
from campaign import read, seed, segments
from compact_runtime import Compact, original
from protocol import HERE,P,digest

def measure(state):
    root=HERE/'pilot-runs'/P['version']/state/'baseline'
    audits=sorted(root.glob('audits/*/decision.json'))
    if not audits:return []
    decision=read(audits[-1]);end=decision['steps']
    data=Compact(HERE/'rollout-dec06/state-capacity'/state/'bundle')
    _,county=np.unique(data.counties,return_inverse=True)
    full=None
    output=[]
    for chain in range(P['chains']):
        lineage=dict(run=read(root/'identity.json'),tier='baseline',chain=chain,seed=seed(state,'baseline',chain))
        labels=np.full(len(county),-1)
        compact=counties=total=0
        for part,head in segments(root/f'chain-{chain}',end,lineage):
            with (part/'deltas.jsonl').open() as changes,(part/'trace.csv').open() as trace:
                for row,line in zip(csv.DictReader(trace),changes,strict=True):
                    updates=json.loads(line)
                    for key,value in updates.items():labels[int(key)]=value
                    if int(row['step'])<=P['burn_in']:continue
                    pop=data.pop>0
                    pairs=county[pop]*data.k+labels[pop]
                    occupied=np.bincount(pairs,minlength=(county.max()+1)*data.k).reshape(-1,data.k)
                    counties+=int(((occupied>0).sum(axis=1)>1).sum()<=data.split_cap)
                    pp=float(row['mean_polsby_popper'])
                    if abs(pp-data.pp_floor)<=1e-12:
                        if full is None:full=original(state)
                        pp=full.pp(labels)
                    compact+=int(pp>=data.pp_floor)
                    total+=1
            with (part/'state.pkl').open('rb') as f:np.testing.assert_array_equal(labels,pickle.load(f)[0])
        if head!=decision['chain_heads'][chain] or total!=end-P['burn_in']:raise ValueError('Audit coverage mismatch')
        output.append(dict(state=state,chain=chain,end=end,retained=total,compactness_floor=data.pp_floor,
                           compactness_pass=compact,county_cap=data.split_cap,county_pass=counties,audit_sha256=digest(audits[-1])))
    return output

if __name__=='__main__':
    rows=[row for state in ('RI','NC','AL','TX','PA') for row in measure(state)]
    dest=HERE/'rollout-dec06/baseline-constraint-shares.csv'
    temp=dest.with_suffix('.tmp')
    with temp.open('w') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    temp.replace(dest)
    references={}
    with (HERE/'rollout-dec06/reference-constraints.csv').open() as f:
        for row in csv.DictReader(f):references.setdefault(row['state'],[]).append(row)
    summary=[]
    for state in sorted(cfg.stem for cfg in (HERE/'states').glob('*.json')):
        plans=references.get(state,[])
        records=[r for r in rows if r['state']==state]
        n=sum(r['retained'] for r in records)
        row=dict(state=state,through=records[0]['end'] if n else None,retained=n,
                 compactness_floor=min((float(p['mean_polsby_popper']) for p in plans),default=None),
                 county_cap=max((int(p['split_counties']) for p in plans),default=None))
        for tier in ('compactness','county'):
            passed=sum(r[f'{tier}_pass'] for r in records)
            row[tier+'_pass']=passed if n else None
            row[tier+'_percent']=100*passed/n if n else None
        summary.append(row)
    target=dest.with_name('baseline-constraint-summary.csv')
    with target.with_suffix('.tmp').open('w') as f:
        w=csv.DictWriter(f,fieldnames=summary[0]);w.writeheader();w.writerows(summary)
    target.with_suffix('.tmp').replace(target)
