"""Compare the two NC reference maps to each method's frozen presidential ensemble."""
import csv
import hashlib
import json
import sys
import numpy as np
from campaign import read, seed, segments
from compact_dispatch import verified
from protocol import HERE, P, digest, election

root=HERE/'pilot-runs/1.0.3/NC/baseline'
decision=read(root/'audits/00051800/decision.json')
assert decision['status']=='frozen' and decision['steps']==51800
data,ident,_=verified('NC')
assert ident==read(root/'identity.json')
legacy=HERE.parent/'paired-paper-freeze-20261201/results'
assert digest(legacy/'nc/results.json')==read(legacy/'manifest.json')['output_sha256']['nc/results.json']
previous=read(legacy/'nc/results.json')['electoral']['President']['cohorts']['Pooled']
names=dict(observed_seats='observed_seats',parity_seats='parity_seats',majority_threshold_pct='majority_tipping_pct',max_gain_1_5pp='continuous_maximum_1_5')
samples=[]
for i in range(P['chains']):
    series=[]
    lineage=dict(chain=i,tier='baseline',seed=seed('NC','baseline',i),run=ident)
    for part,head in segments(root/f'chain-{i}',51800,lineage):
        with (part/'trace.csv').open() as f:
            for row in csv.DictReader(f):
                if int(row['step'])>P['burn_in']:
                    series.append([float(row['pres2024.'+key]) for key in names])
    assert head==decision['chain_heads'][i] and len(series)==51300
    samples.append(series)
values=np.array(samples)
rows=[]
for ref,labels in data.refs.items():
    counts=np.stack([data.votes['pres2024'][labels==j].sum(axis=0) for j in range(data.k)])
    enacted=election(*counts.T)
    for col,(key,oldkey) in enumerate(names.items()):
        old=previous[oldkey]['maps'][ref]
        v=enacted[key]
        dist=values[:,:,col]
        for method,x,median,below,tied,above in [
            ('legacy',old['value'],old['median'],old['below'],old['tied'],old['above']),
            ('1.0.3',v,float(np.median(dist)),int((dist<v).sum()),int((dist==v).sum()),int((dist>v).sum()))]:
            n=below+tied+above
            rows.append(dict(reference=ref,metric=key,method=method,value=x,ensemble_median=median,
                             below=below,tied=tied,above=above,draws=n,at_or_below_pct=100*(below+tied)/n))
out=HERE/'rollout-dec06/NC/pres2024-frozen-replication.csv'
with out.open('w') as f:
    w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
