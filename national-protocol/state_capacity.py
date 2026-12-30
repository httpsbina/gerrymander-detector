"""Benchmark the enrolled state itself; warm one worker before adding the next."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import multiprocessing as mp
import os
from pathlib import Path
import queue
import resource
import shutil
import subprocess
import sys
import tempfile
import time

from mac_sweep import WINDOW, host_sample, priority, select_workers

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'rollout-dec06/state-capacity'


@contextmanager
def host_slot():
    """Keep calibration and production CPU loads disjoint across controllers."""
    with (ROOT/'pilot-queue/mac-isolation.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        yield


def save(path, record):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(record,indent=2)+'\n')
    tmp.replace(path)


def benchmark_worker(state,index,ready,start,zero,result,bundle=None,logs=None):
    priority()
    from campaign import run_chain
    from compact_runtime import original,Compact
    data=Compact(bundle) if bundle else original(state)
    if state=='TX-engineering':
        from protocol import P
        P['elections']=list(data.votes)
    with tempfile.TemporaryDirectory() as scratch:
        path=Path(scratch)
        from start_policy import installed
        with installed(logs if logs is not None else path):
            run_chain(path,data,{'engineering':True},'baseline',index,100)
        ready.put(index)
        start.wait()
        time.sleep(max(0,zero.value-time.monotonic()))
        class Complete(Exception):pass
        steps=0
        def mark(phase,step):
            nonlocal steps
            if phase=='logging':
                if time.monotonic()>=zero.value+WINDOW:raise Complete
                steps+=1
        try:run_chain(path,data,{'engineering':True},'baseline',index,1000000,mark)
        except Complete:pass
        result.put(dict(worker=index,steps=steps,peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))


def trial(state,count,bundle=None):
    ctx=mp.get_context('spawn')
    ready,result=ctx.Queue(),ctx.Queue()
    start,zero=ctx.Event(),ctx.Value('d',0)
    jobs=[]
    logs=OUT/state/'benchmark-starts'/f'{count}-workers-{time.time_ns()}'
    _,swap=host_sample()
    row=dict(state=state,workers=count,policy='pressure-v1',peak_pressure=0,initial_swap_bytes=swap,warmed=0,launched=0)
    # Give memory pressure from a preceding cohort time to clear before measuring.
    for _ in range(180):
        time.sleep(1)
        level,new=host_sample()
        stable=new<=swap
        swap=new
        if level==1 and stable:break
    else:
        row.update(eligible=False,reason='no normal-pressure stable-swap start in 180 seconds',
                   peak_pressure=level,final_swap_bytes=swap)
        return row
    row['initial_swap_bytes']=swap
    def sample():
        nonlocal swap
        level,new=host_sample()
        row['peak_pressure']=max(row['peak_pressure'],level)
        row['final_swap_bytes']=new
        stable=new<=swap
        swap=new
        if level!=1:raise MemoryError(f'kernel pressure {level}')
        if shutil.disk_usage(ROOT).free<100_000_000_000:raise OSError('disk reserve')
        if any(p.exitcode not in (None,0) for p in jobs):raise RuntimeError('worker exited; see log')
        return stable
    try:
        for i in range(count):
            time.sleep(1)
            while not sample():time.sleep(1)
            p=ctx.Process(target=benchmark_worker,args=(state,i,ready,start,zero,result,bundle,logs))
            p.start();jobs.append(p)
            row['launched']+=1
            while True:
                sample()
                try:
                    if ready.get(timeout=.5)!=i:raise RuntimeError('unexpected warm-up receipt')
                    break
                except queue.Empty:pass
            row['warmed']+=1
        zero.value=time.monotonic()+1
        start.set()
        records=[]
        while len(records)<count:
            sample()
            try:records.append(result.get(timeout=.5))
            except queue.Empty:pass
        row.update(eligible=True,seconds=WINDOW,steps_per_hour=sum(r['steps'] for r in records)*3600/WINDOW,workers_detail=records)
    except (MemoryError,RuntimeError) as exc:row.update(eligible=False,reason=str(exc))
    finally:
        for p in jobs:
            if p.is_alive():p.terminate()
        for p in jobs:p.join()
    return row


def sweep(state,counts,bundle=None):
    dest=OUT/state/('compact' if bundle else 'original')
    from protocol import digest
    pin=digest(bundle/'manifest.json') if bundle else None
    if bundle:
        receipt=json.loads((OUT/state/'matched.json').read_text())
        metadata=json.loads((bundle/'manifest.json').read_text())
        if (metadata['config']['state']!=state.removesuffix('-engineering') or
                receipt['bundle']!=pin or receipt['implementation']!=digest(ROOT/'compact_runtime.py') or
                receipt['draws']<2000):
            raise ValueError('This state and compact implementation need matching validation receipts')
    rows=[]
    for count in counts:
        path=dest/f'{count}-workers.json'
        if not path.exists() or json.loads(path.read_text()).get('bundle')!=pin:
            row=trial(state,count,bundle)
            row["bundle"]=pin
            save(path,row)
        rows.append(json.loads(path.read_text()))
    answer=dict(state=state,workers=select_workers(rows),policy='pressure-v1',counts=counts,bundle=pin)
    save(dest/'selection.json',answer)
    return answer


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('state',choices=['RI','NC','AL','TX-engineering'])
    parser.add_argument('counts',nargs='+',type=int)
    parser.add_argument('--bundle',type=Path)
    args=parser.parse_args()
    priority()
    with host_slot():sweep(args.state,args.counts,args.bundle)
