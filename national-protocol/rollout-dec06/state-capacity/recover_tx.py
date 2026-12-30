"""Complete interrupted, isolated TX parity segments, then take the final sweep."""
import csv
import json
import math
from pathlib import Path
import pickle
import sys
import time

out=Path(__file__).resolve().parent
root=out.parents[1]
sys.path[:0]=[str(root),str(out)]
from state_capacity import host_slot,save,sweep
from run_pilot import launch,note
from mac_sweep import priority

folder=out/'TX-engineering'
recovery=folder/'parity-recovery'
goals={'baseline':1100,'compactness':600,'counties':600}

def extend(backend,tier):
    from compact_runtime import original,Compact
    from campaign import run_chain
    from protocol import P
    data=original('TX-engineering') if backend=='original' else Compact(folder/'bundle')
    P['elections']=list(data.votes)
    dest=recovery/tier/backend
    dest.mkdir(parents=True,exist_ok=True)
    def bound_cache(phase,step):
        # Evict memoized GEOS unions. Recomputing an evicted union is exact.
        if phase=='commit' and backend=='original':data.pp_one.cache_clear()
    run_chain(dest,data,{'engineering':'compact-parity'},tier,0,goals[tier],bound_cache)

def verify():
    import numpy as np
    from protocol import digest
    from campaign import seed,segments
    details={}
    max_error=0.
    for tier,end in goals.items():
        lineage={'run':{'engineering':'compact-parity'},'tier':tier,'chain':0,'seed':seed('TX',tier,0)}
        roots=[recovery/tier/b/'chain-0' for b in ('original','compact')]
        for r in roots:list(segments(r,end,lineage))
        hashes=[]
        for stop in range(100,end+1,100):
            a,b=[r/f'{stop:08d}' for r in roots]
            if digest(a/'deltas.jsonl')!=digest(b/'deltas.jsonl'):raise ValueError(f'{tier} assignments differ at {stop}')
            with (a/'state.pkl').open('rb') as x,(b/'state.pkl').open('rb') as y:
                la,ra=pickle.load(x);lb,rb=pickle.load(y)
                np.testing.assert_array_equal(la,lb)
                if ra!=rb:raise ValueError('RNG differs')
            with (a/'trace.csv').open() as x,(b/'trace.csv').open() as y:
                rx,ry=csv.DictReader(x),csv.DictReader(y)
                if rx.fieldnames!=ry.fieldnames:raise ValueError('Trace headers differ')
                for lx,ly in zip(rx,ry,strict=True):
                    for key in lx:
                        if key=='mean_polsby_popper':
                            error=abs(float(lx[key])-float(ly[key]))
                            max_error=max(error,max_error)
                            if error>1e-12:raise ValueError('Polsby-Popper differs')
                        elif lx[key]!=ly[key]:raise ValueError(f'{tier} {key} differs at {lx["step"]}')
            hashes.append(dict(deltas=digest(a/'deltas.jsonl'),original_trace=digest(a/'trace.csv'),compact_trace=digest(b/'trace.csv')))
        details[tier]=hashes
    save(folder/'matched.json',dict(draws=sum(v-1 for v in goals.values()),tiers=details,
         max_abs_polsby_popper_error=max_error,bundle=digest(folder/'bundle/manifest.json'),
         implementation=digest(root/'compact_runtime.py'),validator=digest(Path(__file__)),
         engineering_only=True,recovered_heads=digest(recovery/'recovered-heads.json')))

def main():
    priority()
    with host_slot():
        for tier,end in goals.items():
            for backend in ('original','compact'):
                if (recovery/tier/backend/'chain-0'/f'{end:08d}'/'receipt.json').is_file():continue
                for attempt in (1,2):
                    try:
                        launch([Path(__file__),'extend',backend,tier],folder/f'{tier}-{backend}-{attempt}.log',True)
                        break
                    except RuntimeError:
                        if attempt==2:raise
        verify()
        note('Texas engineering parity passed on 2,297 matched proposals across three tiers, including exact acceptance, assignment and RNG agreement. Beginning final compact 6/12/15 sweep.')
        result=sweep('TX-engineering',[6,12,15],folder/'bundle')
        note(f"Final TX engineering compact sweep selected {result['workers']} workers. Production enrollment still requires certified county controls.")

if __name__=='__main__':
    if len(sys.argv)>1:extend(*sys.argv[2:])
    else:main()
