"""Rescore preserved draws for a stopped selection trial."""
import argparse
import csv
import json
from pathlib import Path
import numpy as np
from compact_runtime import Compact
from campaign import segments
from protocol import P
from pilot_queue import atomic_text
from pa_test_geography import NumericGraph, Scorer
from surcharge_selection import ROOT,bundle

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('state',nargs='?',default='PA',choices=['PA','NC','AL','TX'])
    parser.add_argument('weight',nargs='?',type=float,default=0.5)
    args=parser.parse_args()
    root=ROOT/args.state/str(args.weight)
    if (args.state,args.weight)!=('PA',0.5) and not (ROOT/f'hold-{args.state}-{args.weight}.json').is_file():
        raise ValueError('Trial must be stopped before partial scoring')
    data=(NumericGraph if args.state=='PA' else Compact)(bundle(args.state))
    mask=data.pop>0
    _,counties=np.unique(data.counties[mask],return_inverse=True)
    rows=[]
    for i in range(P['chains']):
        c=root/f'chain-{i}'
        end=max(int(p.parent.name) for p in c.glob('*/receipt.json'))
        ident=json.loads((c/'00000100/receipt.json').read_text())['identity']
        labels=np.full(len(data.pop),-1)
        scorer=Scorer() if args.state=='PA' else None
        hits=dict(compactness=0,counties=0,both=0);retained=0
        for part,head in segments(c,end,ident):
            with (part/'trace.csv').open() as tr,(part/'deltas.jsonl').open() as df:
                for row,line in zip(csv.DictReader(tr),df,strict=True):
                    for k,v in json.loads(line).items():labels[int(k)]=v
                    if int(row['step'])<=P['burn_in']:continue
                    pp=scorer.pp(labels) if scorer else float(row['mean_polsby_popper'])
                    if scorer is None and abs(pp-data.pp_floor)<=1e-12:pp=data.pp(labels)
                    compact=pp>=data.pp_floor
                    nsplit=(np.bincount(np.unique(counties*data.k+labels[mask])//data.k)>1).sum()
                    county=nsplit<=data.split_cap
                    for k,ok in [('compactness',compact),('counties',county),('both',compact and county)]:hits[k]+=int(ok)
                    retained+=1
        assert retained==max(0,end-P['burn_in'])
        rows.append(dict(chain=i,end=end,head=head,hits=hits,retained=retained))
        atomic_text(root/'partial-shares.json',json.dumps(dict(state=args.state,weight=args.weight,complete_rescore=len(rows)==8,chains=rows),indent=2))
if __name__=='__main__':main()
