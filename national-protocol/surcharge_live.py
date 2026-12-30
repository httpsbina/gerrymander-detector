"""Publish the selected trial evidence, then schedule the six constrained production cohorts."""
import csv
import fcntl
import io
import json
import os
import pickle
import shutil
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

import campaign
from compact_dispatch import verified, RUNS
from pilot_queue import atomic_text
from protocol import HERE,P,digest,schedule
from state_capacity import host_slot
from surcharge_selection import ROOT,PREVIOUS,END,collect,powered,host_sample,priority

from adaptive_surcharge import RELEASE,verify_lock
STATES=('RI','NC','AL')
TIERS=('compactness','counties')


def publish(path,data):
    content=json.dumps(data,indent=2,sort_keys=True)+'\n'
    if path.is_file():
        if json.loads(path.read_text())!=data:raise ValueError(f'Conflicting evidence at {path}')
    else:atomic_text(path,content)


def starts(state,weight):
    data,_,_=verified(state)
    bundle_pin=digest(HERE/'rollout-dec06/state-capacity'/state/'bundle/manifest.json')
    previous=weight==0.75 and state in ('NC','AL')
    source=(PREVIOUS if previous else ROOT)/state/str(weight)
    found={t:[] for t in TIERS}
    for i in range(P['chains']):
        c=source/f'chain-{i}'
        pin_file=c/('shares.json' if previous else 'occupancy.json')
        pin=campaign.read(pin_file)
        ident=campaign.read(c/'00000100/receipt.json')['identity']
        if ident['run']['weight']!=weight or ident['run']['bundle']!=bundle_pin or ident['seed']!=campaign.seed(state,'baseline',i):
            raise ValueError('Different source kernel, graph or seed')
        labels=np.full(len(data.pop),-1)
        chosen={}
        for part,head in campaign.segments(c,END,ident):
            if len(chosen)==len(TIERS):continue
            with (part/'trace.csv').open() as f,(part/'deltas.jsonl').open() as d:
                for row,delta in zip(csv.DictReader(f),d,strict=True):
                    for k,v in json.loads(delta).items():labels[int(k)]=v
                    step=int(row['step'])
                    if step<=P['burn_in']:continue
                    for tier in TIERS:
                        if tier in chosen:continue
                        if tier=='compactness' and float(row['mean_polsby_popper'])<data.pp_floor-1e-12:continue
                        if not data.tier_feasible(labels,tier):continue
                        data.audit_assignment(labels)
                        chosen[tier]=dict(chain=i,step=step,segment=part.name,segment_sha256=head,
                            source=str(c.relative_to(HERE)),source_head=pin['head'],trial_record_sha256=digest(pin_file),
                            bundle_sha256=bundle_pin,labels=labels.tolist())
                    if len(chosen)==len(TIERS):break
        if head!=pin['head']:raise ValueError('Trial terminal head differs')
        for t in chosen:found[t].append(chosen[t])
    return found


def status(state,tier,steps,message,decision=None):
    marker=f'<!-- constrained-104 {state} {tier} {steps} -->'
    with (HERE/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        path=HERE/'status.csv'
        with path.open() as f:
            reader=csv.DictReader(f);fields=reader.fieldnames;rows=list(reader)
        for row in rows:
            if (row['state'],row['tier'])==(state,tier):
                row.update(protocol='1.0.4',status=message,steps=steps,passing_statistics=decision['pass_count'] if decision else '')
        stream=io.StringIO();wr=csv.DictWriter(stream,fieldnames=fields);wr.writeheader();wr.writerows(rows)
        atomic_text(path,stream.getvalue())
        h=HERE.parent/'HANDOFF.md'
        if marker not in h.read_text():
            with h.open('a') as f:f.write(f'\n{marker}\n\n{state} {tier}, protocol 1.0.4: {message}.\n')


def batch(state,tier):
    root=RUNS/'1.0.4'/state/tier
    prior=campaign.history(root)
    if prior and campaign.decide(prior)[0] in ('stalled','frozen','did not converge'):return False
    follow=schedule()[len(prior)]
    heads=[max((int(f.parent.name) for f in (root/f'chain-{i}').glob('[0-9]*/receipt.json')),default=0) for i in range(P['chains'])]
    end=P['plan_interval'] if min(heads)<P['plan_interval'] else follow
    todo=[i for i,n in enumerate(heads) if n<end]
    active={}
    warming=None
    _,swap=host_sample()
    with TemporaryDirectory() as temp:
        try:
            while active or todo:
                time.sleep(1)
                level,new=host_sample();ac=powered()
                can_add=ac and level==1 and new<=swap;swap=new
                if shutil.disk_usage(root).free<100_000_000_000:raise OSError('Disk reserve')
                for child in list(active):
                    if child.poll() is None:continue
                    i,m=active.pop(child)
                    if child.returncode:raise RuntimeError(f'{state}/{tier}/{i} failed; see worker log')
                    if warming is child:warming=None
                if (not ac or level!=1) and active:
                    child=next(reversed(active));i,m=active.pop(child)
                    child.terminate();child.wait();m.unlink(missing_ok=True);todo.insert(0,i)
                    if warming is child:warming=None
                elif can_add and todo:
                    if warming and not active[warming][1].exists():continue
                    i=todo.pop(0);m=Path(temp)/str(i)
                    cmd=[sys.executable,'-Bu',str(RELEASE/'locked_method.py'),state,tier,str(HERE/'pilot-data'),str(RUNS),str(i),str(end),str(m)]
                    with (root/f'worker-{i}.log').open('a') as f:child=subprocess.Popen(cmd,stdout=f,stderr=subprocess.STDOUT)
                    active[child]=(i,m);warming=child
        finally:
            for child in active:
                if child.poll() is None:child.terminate()
            for child in active:child.wait()
    if end==follow:
        subprocess.run([sys.executable,'-Bu',str(RELEASE/'campaign.py'),'audit',state,tier,str(HERE/'pilot-data'),str(RUNS),'--end',str(end)],check=True)
        audit=root/'audits'/f'{end:08d}'
        rec=campaign.read(audit/'decision.json')
        with (audit/'diagnostics.csv').open() as f:drops=[r['metric'] for r in csv.DictReader(f) if r['ess_decline']=='True']
        status(state,tier,end,f"{rec['status']} at {end:,}; {rec['pass_count']}/12 statistics; ESS declines: {', '.join(drops) or 'none'}",rec)
    else:status(state,tier,end,f'eight chains started from eight verified qualifying draws and committed {end} steps each')
    return True


def main():
    priority()
    while not (ROOT/'selection.json').is_file():time.sleep(20)
    lock=campaign.read(ROOT/'selection.json')
    rows=verify_lock(lock)
    if rows!=lock['rows']:raise ValueError('Selection evidence changed')
    if lock['weight'] is None:
        print('No weight qualified in every state.',flush=True)
        return
    w=lock['weight']
    while not all((ROOT/'RI'/str(w)/f'chain-{i}'/'occupancy.json').exists() for i in range(P['chains'])):time.sleep(20)
    cohorts=[]
    for state in STATES:
        by_tier=starts(state,w)
        for tier,records in by_tier.items():
            if len(records)!=P['chains']:
                print(state,tier,'held; qualifying independent test chains',len(records),flush=True)
                continue
            root=RUNS/'1.0.4'/state/tier;root.mkdir(parents=True,exist_ok=True)
            publish(root/'selection.json',lock)
            publish(root/'start-set.json',dict(state=state,tier=tier,weight=w,starts=records))
            cohorts.append((state,tier))
    while cohorts:
        pending=[]
        for state,tier in cohorts:
            with host_slot():
                power=subprocess.Popen(['/usr/bin/caffeinate','-is','-w',str(os.getpid())])
                try:
                    if batch(state,tier):pending.append((state,tier))
                finally:
                    power.terminate()
                    power.wait()
        cohorts=pending


if __name__=='__main__':
    with (ROOT/'production-controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        main()
