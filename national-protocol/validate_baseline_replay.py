"""Compare two independent baseline replays and every tier decision on each proposal.

This engineering check remains available when a constrained fixed-seed chain
cannot initialize. It never substitutes a baseline start for a production seed.
"""
import csv
import json
import math
import pickle
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from campaign import run_chain
from compact_runtime import Compact,original
from mac_sweep import host_sample
from protocol import HERE,P,digest
from state_capacity import save


def validate(state,folder):
    native=original(state)
    compact=Compact(folder/'bundle')
    n=2100
    counts={tier:0 for tier in P['tiers']}
    max_pp_error=0.
    segment_hashes=[]
    def guard(phase,step):
        if phase=='logging' and step%10==0 and host_sample()[0]!=1:
            raise RuntimeError('Kernel pressure warning during validation')
    with TemporaryDirectory() as tmp:
        roots=[]
        for name,data in [('native',native),('compact',compact)]:
            root=Path(tmp)/name
            root.mkdir()
            from start_policy import installed
            with installed(folder/'validation-starts'/name):run_chain(root,data,{'engineering':'mmap-candidate-comparison'},'baseline',0,n,guard)
            roots.append(root/'chain-0')
        labels=np.full(len(compact.ids),-1)
        for stop in range(100,n+1,100):
            left,right=[root/f'{stop:08d}' for root in roots]
            if digest(left/'deltas.jsonl')!=digest(right/'deltas.jsonl'):
                raise ValueError(f'Assignment mismatch at segment {stop}')
            with (left/'state.pkl').open('rb') as a,(right/'state.pkl').open('rb') as b:
                la,ra=pickle.load(a);lb,rb=pickle.load(b)
            np.testing.assert_array_equal(la,lb)
            if ra!=rb:raise ValueError('RNG mismatch')
            with (left/'trace.csv').open() as a,(right/'trace.csv').open() as b,(left/'deltas.jsonl').open() as d:
                x,y=csv.DictReader(a),csv.DictReader(b)
                if x.fieldnames!=y.fieldnames:raise ValueError('Trace columns differ')
                for lx,ly,delta in zip(x,y,d,strict=True):
                    for key,value in json.loads(delta).items():labels[int(key)]=value
                    for key in lx:
                        if key=='mean_polsby_popper':
                            error=abs(float(lx[key])-float(ly[key]))
                            max_pp_error=max(max_pp_error,error)
                            if error>1e-12:raise ValueError('Polsby–Popper mismatch')
                        elif lx[key]!=ly[key]:raise ValueError(f'{key} differs on step {lx["step"]}')
                    for tier in P['tiers']:
                        original_ok=native.tier_feasible(labels,tier)
                        if original_ok!=compact.tier_feasible(labels,tier):
                            raise ValueError(f'{tier} feasibility mismatch on step {lx["step"]}')
                        counts[tier]+=int(original_ok)
                    guard('logging',int(lx['step']))
            segment_hashes.append(dict(native_trace=digest(left/'trace.csv'),compact_trace=digest(right/'trace.csv'),deltas=digest(left/'deltas.jsonl')))
    save(folder/'matched.json',dict(state=state,draws=n-1,bundle=digest(folder/'bundle/manifest.json'),
         implementation=digest(HERE/'compact_runtime.py'),validator=digest(Path(__file__)),
         design='two independent baseline chains; all tier feasibility decisions checked for every proposal',
         feasible_counts_including_initial_state=counts,max_abs_polsby_popper_error=max_pp_error,segments=segment_hashes))


if __name__=='__main__':validate(sys.argv[1],Path(sys.argv[2]))
