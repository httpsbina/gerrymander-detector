"""Select the prospective county-tree proposal without enrolling pre-gate states."""
import csv
import json
import os
import pickle
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from gerrychain.tree import random_spanning_tree
import campaign
from compact_dispatch import verified
from compact_runtime import Compact, build, original
from mac_sweep import host_sample, priority
from pilot_queue import atomic_text
from protocol import HERE, P, digest
from start_policy import installed
from state_capacity import host_slot, OUT

ROOT=HERE/'rollout-dec06/surcharge-selection'
PREVIOUS=HERE/'rollout-dec06/county-surcharge-104'
TESTS=[(s,w) for w in (0.5,0.75) for s in ('NC','AL','TX','PA') if w==0.5 or s in ('TX','PA')]
END=3000


def powered():
    raw=subprocess.check_output(['/usr/sbin/ioreg','-a','-r','-c','AppleSmartBattery'])
    return bool(plistlib.loads(raw)[0]['ExternalConnected'])


def bundle(state):
    if state in ('NC','AL','RI'):
        return OUT/state/'bundle'
    return ROOT/'geography-bundles'/state


def prepare(state):
    if state in ('TX','PA'):
        gate=campaign.read(HERE/'rollout-dec06'/state/'gate103.json')
        failures={k for k,v in gate.items() if v.get('status')=='fail'}
        if failures-{'county_votes','source/county_returns'}:
            raise ValueError(f'{state} gate failures require inspection: {failures}')
        if state=='PA' and not bundle(state).exists():
            from pa_test_geography import build as build_pa
            build_pa(bundle(state))
        if not bundle(state).exists():
            # This scoped loader has no votes and produces no enrollment evidence.
            with patch('protocol.reconcile_votes',return_value=({},dict(scope='geography only'))):
                build(original(state),bundle(state))
    else:
        verified(state)


def draw_counts(state,weight,chain,root,data,ident):
    lineage=dict(chain=chain,tier='baseline',seed=campaign.seed(state,'baseline',chain),run=ident)
    labels=np.full(len(data.pop),-1)
    pop=data.pop>0
    _,county=np.unique(data.counties[pop],return_inverse=True)
    hits=dict(compactness=0,counties=0,both=0)
    starts={}
    count=0
    native=None
    if state=='PA':
        from pa_test_geography import Scorer
        native=Scorer()
    for part,head in campaign.segments(root/f'chain-{chain}',END,lineage):
        with (part/'trace.csv').open() as trace,(part/'deltas.jsonl').open() as deltas:
            for row,delta in zip(csv.DictReader(trace),deltas,strict=True):
                for key,val in json.loads(delta).items():
                    labels[int(key)]=val
                step=int(row['step'])
                if step<=P['burn_in']:continue
                count+=1
                pp=native.pp(labels) if native else float(row['mean_polsby_popper'])
                if native is None and abs(pp-data.pp_floor)<=1e-12:pp=data.pp(labels)
                split=int((np.bincount(np.unique(county*data.k+labels[pop])//data.k)>1).sum())
                passes=dict(compactness=pp>=data.pp_floor,counties=split<=data.split_cap)
                passes['both']=all(passes.values())
                for tier,passed in passes.items():
                    if not passed:continue
                    hits[tier]+=1
                    if tier not in starts:
                        starts[tier]=dict(chain=chain,step=step,receipt=head,labels=labels.tolist())
        with (part/'state.pkl').open('rb') as f:np.testing.assert_array_equal(labels,pickle.load(f)[0])
    assert count==END-P['burn_in']
    rec=dict(state=state,weight=weight,chain=chain,head=head,retained=count,hits=hits,starts=starts)
    atomic_text(root/f'chain-{chain}'/'occupancy.json',json.dumps(rec))


def worker(state,weight,chain,marker):
    priority()
    path=bundle(state)
    if state=='PA':
        from pa_test_geography import NumericGraph
        data=NumericGraph(path)
    else:
        data=Compact(path)
    root=ROOT/state/str(weight)
    ident=dict(scope='surcharge selection only',state=state,weight=weight,bundle=digest(path/'manifest.json'),
               release=digest(HERE/'release.json'),runner=digest(Path(__file__)))
    for node in data.graph:data.graph.nodes[node]['county']=data.counties[node]
    def tree(graph,region_surcharge=None):
        if region_surcharge:raise ValueError('Double surcharge')
        return random_spanning_tree(graph,region_surcharge={'county':weight})
    def mark(phase,step):
        if phase=='commit' and not marker.exists():marker.touch()
    with installed(root),patch.object(campaign,'SparseTree',return_value=tree):
        campaign.run_chain(root,data,ident,'baseline',chain,END,mark)
    draw_counts(state,weight,chain,root,data,ident)


def run_wave(state,weight):
    prepare(state)
    root=ROOT/state/str(weight)
    root.mkdir(parents=True,exist_ok=True)
    jobs=[i for i in range(P['chains']) if not (root/f'chain-{i}'/'occupancy.json').exists()]
    active={}
    warming=None
    _,swap=host_sample()
    with TemporaryDirectory() as tmp:
        try:
            while jobs or active:
                time.sleep(1)
                level,new=host_sample()
                ac=powered()
                can_add=level==1 and new<=swap and ac
                swap=new
                if shutil.disk_usage(root).free<100_000_000_000:raise OSError('Disk reserve')
                for p in list(active):
                    if p.poll() is None:continue
                    chain,marker=active.pop(p)
                    if p.returncode:raise RuntimeError(f'{state} {weight} chain {chain} failed')
                    if warming is p:warming=None
                if active and (level!=1 or not ac):
                    p=next(reversed(active));chain,marker=active.pop(p)
                    p.terminate();p.wait();jobs.insert(0,chain);marker.unlink(missing_ok=True)
                    if warming is p:warming=None
                elif jobs and can_add:
                    if warming and not active[warming][1].exists():continue
                    chain=jobs.pop(0);marker=Path(tmp)/str(chain)
                    with (root/f'worker-{chain}.log').open('a') as f:
                        p=subprocess.Popen([sys.executable,'-Bu',__file__,state,str(weight),str(chain),str(marker)],stdout=f,stderr=subprocess.STDOUT)
                    active[p]=(chain,marker);warming=p
        finally:
            for p in active:
                if p.poll() is None:p.terminate()
            for p in active:p.wait()


def collect(state,w):
    folder=(PREVIOUS if w==0.75 and state in ('NC','AL') else ROOT)/state/str(w)
    results=[]
    for i in range(8):
        file=folder/f'chain-{i}'/('shares.json' if folder.parents[1]==PREVIOUS else 'occupancy.json')
        r=campaign.read(file)
        assert (r['state'],r['weight'],r['chain'],r['retained'])==(state,w,i,2500)
        results.append((r['hits']['both'] if 'hits' in r else r['both'],digest(file)))
    return dict(state=state,weight=w,both=sum(x for x,_ in results),retained=20000,chains=[h for _,h in results])


def select():
    rows=[collect(s,w) for s in ('NC','AL','TX','PA') for w in (0.5,0.75)]
    choice=next((w for w in (0.5,0.75) if all(r['both']>=1000 for r in rows if r['weight']==w)),None)
    atomic_text(ROOT/'selection.json',json.dumps(dict(weight=choice,rows=rows),indent=2))
    return choice


if __name__=='__main__':
    if len(sys.argv)>1:
        s,w,i,ready=sys.argv[1:];worker(s,float(w),int(i),Path(ready))
    else:
        priority(); ROOT.mkdir(exist_ok=True)
        with host_slot():
            for s,w in TESTS:
                print(time.ctime(),s,w,flush=True)
                run_wave(s,w)
            selected=select()
            print('Selected',selected,flush=True)
            if selected is not None:run_wave('RI',selected)
