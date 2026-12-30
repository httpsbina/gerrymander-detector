"""Mac queue for active prospective baselines. Frozen supplements stay paused."""
import argparse
import csv
import io
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

from campaign import decide,history,identity,read,run_chain,seed,segments
from compact_dispatch import OUT,QUEUE,RUNS,stage_script,verified
from compact_runtime import Compact
from mac_sweep import host_sample,priority
from pilot_queue import atomic_text
from protocol import HERE,P,digest,schedule
from start_policy import installed
from state_capacity import host_slot

SUP=HERE/'baseline-extensions'
STATES=('NC','TX')
LOG=HERE/'rollout-dec06/baseline-only'
CHUNK=1000

def head(root,i):
    return max((int(p.parent.name) for p in (root/f'chain-{i}').glob('[0-9]*/receipt.json')),default=0)

def frozen_branch(state,source,decision):
    dest=SUP/state
    if dest.exists():
        pin=read(dest/'continuation.json')
        if pin['audit']!=digest(decision):raise ValueError('Frozen parent changed')
        return dest
    SUP.mkdir(exist_ok=True)
    audit=read(decision)
    if audit['status']!='frozen':raise ValueError('Expected frozen parent')
    ident=read(source/'identity.json')
    with TemporaryDirectory(dir=SUP) as tmp:
        stage=Path(tmp)/state;stage.mkdir()
        for i in range(P['chains']):
            folder=stage/f'chain-{i}';folder.mkdir()
            lineage=dict(run=ident,tier='baseline',chain=i,seed=seed(state,'baseline',i))
            for part,pin in segments(source/f'chain-{i}',audit['steps'],lineage):
                (folder/part.name).symlink_to(part.resolve(),target_is_directory=True)
            if pin!=audit['chain_heads'][i]:raise ValueError('Frozen parent receipt differs')
        shutil.copyfile(source/'identity.json',stage/'identity.json')
        atomic_text(stage/'continuation.json',json.dumps(dict(state=state,audit=digest(decision),
                    parent=str(source),parent_steps=audit['steps'],chain_heads=audit['chain_heads']),indent=2))
        stage.rename(dest)
    return dest

def worker(state,root,chain,end,ready):
    priority()
    data,ident,enrolled=verified(state)
    source=RUNS/P['version']/state/'baseline'
    if root==source:
        prior=history(source)
        if prior and decide(prior)[0] in ('stalled','frozen','did not converge'):
            raise ValueError('Terminal production result')
        if end>schedule()[len(prior)]:raise ValueError('Worker requested past its next audit')
    elif root==SUP/state:
        parent=read(root/'continuation.json')
        frozen=source/'audits'/f"{parent['parent_steps']:08d}"/'decision.json'
        if digest(frozen)!=parent['audit'] or read(frozen)['status']!='frozen':
            raise ValueError('Invalid supplemental parent')
    else:raise ValueError('Unexpected baseline output path')
    if end>P['step_cap'] or end%P['plan_interval']:raise ValueError('Invalid segment end')
    if read(root/'identity.json')!=ident:raise ValueError('Source identity changed')
    def mark(phase,step):
        if phase=='commit' and not ready.exists():ready.touch()
    with (root/'wave.lock').open('a') as lock, installed(root):
        fcntl.flock(lock,fcntl.LOCK_SH)
        run_chain(root,data,ident,'baseline',chain,end,mark)

def run_jobs(state,root,end,limit):
    todo=[i for i in range(P['chains']) if head(root,i)<end]
    active={}
    warming=None
    _,swap=host_sample()
    with TemporaryDirectory() as tmp:
        try:
            while todo or active:
                time.sleep(.5)
                level,new=host_sample();can_add=(level==1 and new<=swap);swap=new
                if shutil.disk_usage(root).free<100_000_000_000:raise OSError('Disk reserve')
                for child in list(active):
                    if child.poll() is None:continue
                    i,marker=active.pop(child)
                    if child.returncode:raise RuntimeError(f'{state} chain {i} failed: see worker log')
                    if warming is child:warming=None
                if level!=1 and active:
                    child=next(reversed(active));i,marker=active.pop(child)
                    child.terminate();child.wait();marker.unlink(missing_ok=True);todo.insert(0,i)
                    if warming is child:warming=None
                elif can_add and todo and len(active)<limit:
                    if warming is not None and not active[warming][1].exists():continue
                    i=todo.pop(0);marker=Path(tmp)/str(i)
                    with (LOG/f'{state}-{i}.log').open('a') as log:
                        child=subprocess.Popen([sys.executable,__file__,'worker',state,str(root),str(i),str(end),str(marker)],stdout=log,stderr=subprocess.STDOUT)
                    active[child]=(i,marker);warming=child
        finally:
            for child in active:
                if child.poll() is None:child.terminate()
            for child in active:child.wait()

def record_progress(state,root,official,heads):
    supplemental=root!=official
    receipt=dict(state=state,branch='supplemental' if supplemental else 'production',
                 path=str(root),heads=heads,recorded_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'))
    atomic_text(LOG/f'{state}-latest.json',json.dumps(receipt,indent=2))
    with (HERE/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        table=HERE/'status.csv'
        with table.open() as f:
            reader=csv.DictReader(f);fields=reader.fieldnames;rows=list(reader)
        desc=f"baseline heads {min(heads):,}–{max(heads):,}; sharing Mac"
        for row in rows:
            if row['state']==state and row['tier']=='baseline':
                row['status']=('frozen; supplemental ' if supplemental else 'running; ')+desc
        stream=io.StringIO();writer=csv.DictWriter(stream,fieldnames=fields)
        writer.writeheader();writer.writerows(rows);atomic_text(table,stream.getvalue())


def batch(state):
    if state=='TX':
        from texas_baseline_gate import prepare
        if not prepare():return
    source=RUNS/P['version']/state/'baseline'
    owner=QUEUE/f'{state}.owner'
    if owner.exists() and owner.read_text().strip()!='mac':return
    with (QUEUE/f'{state}.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not owner.exists():atomic_text(owner,'mac\n')
        prior=history(source)
        outcome=decide(prior)[0] if prior else 'running'
        if outcome in ('stalled','did not converge','frozen'):return
        root=source
        goal=schedule()[len(prior)]
        least=min(head(root,i) for i in range(P['chains']))
        end=min(goal,least+CHUNK)
        width=read(OUT/state/'compact/selection.json')['workers']
        if not width:return
        if least<end:
            print(time.ctime(),state,'supplement' if root!=source else 'baseline',end,flush=True)
            run_jobs(state,root,end,width)
            record_progress(state,root,source,[head(root,i) for i in range(P['chains'])])
        if root==source and end==goal:
            env=dict(os.environ,PYTHONPATH=str(HERE)+os.pathsep+os.environ.get('PYTHONPATH',''))
            subprocess.run([sys.executable,str(stage_script(root)),'stage',state,'--tier','baseline','--end',str(goal)],env=env,check=True)

def main():
    priority();LOG.mkdir(parents=True,exist_ok=True)
    with (QUEUE/'baseline-only.lock').open('a') as daemon:
        fcntl.flock(daemon,fcntl.LOCK_EX|fcntl.LOCK_NB)
        atomic_text(LOG/'controller.pid',f'{os.getpid()}\n')
        while True:
            for state in STATES:
                try:
                    if state=='TX':
                        inbox=HERE/'pilot-inputs/TX'
                        controls=read(HERE/'pilot-data/TX/controls.json')
                        if ('county_returns' not in controls['sources'] and
                                not all((inbox/name).is_file() for name in ('county_returns.csv','county_returns.csv.receipt.json'))):
                            continue
                    source=RUNS/P['version']/state/'baseline'
                    previous=history(source)
                    if previous and decide(previous)[0] in ('frozen','stalled','did not converge'):
                        continue
                    with host_slot():
                        power=subprocess.Popen(['/usr/bin/caffeinate','-is','-w',str(os.getpid())])
                        try:
                            batch(state)
                        finally:
                            power.terminate()
                            power.wait()
                except Exception as exc:print(time.ctime(),state,repr(exc),flush=True)
            time.sleep(30)

if __name__=='__main__':
    if sys.argv[1:] and sys.argv[1]=='worker':
        _,_,state,folder,c,n,ready=sys.argv
        worker(state,Path(folder),int(c),int(n),Path(ready))
    else:main()
