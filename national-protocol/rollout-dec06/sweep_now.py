"""Run the published Texas benchmark with available-memory eligibility, including warm-up."""
import json,multiprocessing as mp,os,queue,shutil,sys,time
from pathlib import Path
R=Path(__file__).resolve().parent
sys.path[:0]=[str(R/'monitor-deps'),str(R.parent)]
import psutil
from mac_sweep import WINDOW,worker,priority
D=R/'sweep-available'
def sweep(n):
    ctx=mp.get_context('spawn')
    ready,out=ctx.Queue(),ctx.Queue()
    start=ctx.Event()
    clock=ctx.Value('d',0)
    jobs=[]
    low=psutil.virtual_memory().available
    def check():
        nonlocal low
        low=min(low,psutil.virtual_memory().available)
        if low<4*2**30:raise MemoryError('available memory below 4 GiB')
        if shutil.disk_usage(D).free<10**11:raise RuntimeError('disk reserve')
        if any(p.exitcode not in (0,None) for p in jobs):raise RuntimeError('benchmark child exited')
    try:
        for i in range(n):
            check()
            proc=ctx.Process(target=worker,args=(i,ready,start,clock,out))
            proc.start();jobs.append(proc)
            time.sleep(.15)
        done=set()
        while len(done)<n:
            check()
            try:done.add(ready.get(timeout=.2))
            except queue.Empty:pass
        clock.value=time.monotonic()+1;start.set()
        results=[]
        while len(results)<n:
            check()
            try:results.append(out.get(timeout=.2))
            except queue.Empty:pass
        return dict(workers=n,eligible=True,seconds=WINDOW,steps_per_hour=sum(v['steps'] for v in results)*3600/WINDOW,minimum_available=low,detail=results)
    except (MemoryError,RuntimeError) as exc:
        return dict(workers=n,eligible=False,minimum_available=low,reason=str(exc))
    finally:
        for p in jobs:
            if p.is_alive():p.terminate()
        for p in jobs:p.join()
def main():
    priority()
    # Only wait for the existing, identified legacy NC worker to complete normally.
    if psutil.pid_exists(56239):
        p=psutil.Process(56239)
        if any('campaign.py' in a for a in p.cmdline()) and 'NC' in p.cmdline():p.wait()
    rows=[]
    for n in (6,12,15):
        row=sweep(n);rows.append(row)
        (D/f'{n}.json').write_text(json.dumps(row,indent=2))
        print(time.ctime(),row,flush=True)
    ok=[v for v in rows if v['eligible']]
    (D/'selection.json').write_text(json.dumps({'workers':max(ok,key=lambda r:r['steps_per_hour'])['workers'] if ok else None,'metric':'psutil.virtual_memory().available'},indent=2))
if __name__=='__main__':main()
