"""Verify pilot occupancy and compare the same retained window in production."""
import csv
import io
import json
import pickle
import sys

import numpy as np

from campaign import read, seed, segments
from county_surcharge_pilot import END, ROOT, STATES, WEIGHTS, folder
from pilot_queue import atomic_text
from protocol import HERE, P, digest
from state_capacity import OUT


def write_csv(name,rows):
    text=io.StringIO()
    writer=csv.DictWriter(text,fieldnames=rows[0])
    writer.writeheader()
    writer.writerows(rows)
    atomic_text(ROOT/name,text.getvalue())


def count(state,weight):
    base=not weight
    root=HERE/'pilot-runs'/P['version']/state/'baseline' if base else folder(state,weight)
    bundle=OUT/state/'bundle'
    meta=read(bundle/'manifest.json')
    occupied=np.load(bundle/'population.npy',mmap_mode='r')>0
    _, county=np.unique(np.load(bundle/'county.npy',mmap_mode='r')[occupied],return_inverse=True)
    k=meta['districts']
    floor=meta['pp_floor']
    cap=meta['split_cap']
    rows=[]
    for i in range(P['chains']):
        chain=root/f'chain-{i}'
        if base:
            lineage=dict(run=read(root/'identity.json'),tier='baseline',chain=i,seed=seed(state,'baseline',i))
        else:
            lineage=read(chain/'00000100/receipt.json')['identity']
            assert lineage['chain']==i and lineage['run']['weight']==weight
            assert lineage['run']['bundle']==digest(bundle/'manifest.json')
            assert lineage['run']['production']==read(HERE/'pilot-runs'/P['version']/state/'baseline/identity.json')
            assert lineage['seed']==seed(state,'baseline',i)
        labels=np.full(len(occupied),-1)
        n=pp_n=county_n=both_n=0
        for segment,head in segments(chain,END,lineage):
            with (segment/'trace.csv').open() as f, (segment/'deltas.jsonl').open() as d:
                for row,delta in zip(csv.DictReader(f),d,strict=True):
                    for key,val in json.loads(delta).items():
                        labels[int(key)]=val
                    if int(row['step'])<=P['burn_in']:
                        continue
                    raw=float(row['mean_polsby_popper'])
                    if abs(raw-floor)<=1e-12:
                        from compact_runtime import original
                        if 'geom' not in locals():
                            geom=original(state)
                        raw=geom.pp(labels)
                    pairs=county*k+labels[occupied]
                    # Each distinct county/district pair counts once.
                    split=(np.bincount(np.unique(pairs)//k)>1).sum()
                    pp=raw>=floor
                    counties=bool(split<=cap)
                    pp_n+=pp
                    county_n+=counties
                    both_n+=pp and counties
                    n+=1
            with (segment/'state.pkl').open('rb') as f:
                np.testing.assert_array_equal(labels,pickle.load(f)[0])
        assert n==END-P['burn_in']
        result=dict(state=state,weight=weight,chain=i,steps=END,retained=n,pp_floor=floor,split_cap=cap,
                    compact=pp_n,county=county_n,both=both_n,head=head)
        if not base:
            assert result==read(chain/'shares.json')
        rows.append(result)
    return rows


def main():
    baseline_only=sys.argv[1:]==['baseline']
    rows=[r for state in STATES for weight in ((0,) if baseline_only else (0,*WEIGHTS)) for r in count(state,weight)]
    write_csv('baseline-first-3000.csv' if baseline_only else 'verified-per-chain.csv',rows)
    if baseline_only:
        return
    summary=[]
    for state in STATES:
        for w in (0,*WEIGHTS):
            subset=[r for r in rows if r['state']==state and r['weight']==w]
            n=sum(r['retained'] for r in subset)
            row=dict(state=state,weight=w,chains=len(subset),steps=END,retained=n,
                     pp_floor=subset[0]['pp_floor'],county_cap=subset[0]['split_cap'])
            for key in ('compact','county','both'):
                hits=[r[key] for r in subset]
                row[key+'_hits']=sum(hits)
                row[key+'_pct']=100*sum(hits)/n
                row[key+'_chain_min_pct']=100*min(hits)/subset[0]['retained']
                row[key+'_chain_max_pct']=100*max(hits)/subset[0]['retained']
            summary.append(row)
    write_csv('summary.csv',summary)


if __name__=='__main__':
    main()
