"""Repeat the same timed benchmark with one worker at a time warming the shared host."""
import json,multiprocessing as mp,queue,shutil,sys,time
from pathlib import Path
R=Path(__file__).resolve().parent
sys.path.insert(0,str(R.parent))
from mac_sweep import WINDOW,host_sample,priority,select_workers,worker

def trial(count):
    ctx=mp.get_context('spawn')
    ready,result=ctx.Queue(),ctx.Queue()
    start=ctx.Event()
    zero=ctx.Value('d',0)
    jobs=[]
    _,swap=host_sample()
    data=dict(policy='pressure-v1',workers=count,peak_pressure=0,samples=0,initial_swap_bytes=swap,warmed=0)
    def sample():
        nonlocal swap
        level,new=host_sample()
        data['samples']+=1
        data['peak_pressure']=max(data['peak_pressure'],level)
        data['final_swap_bytes']=new
        stable=new<=swap
        swap=new
        if level!=1:raise MemoryError(f'kernel pressure {level}')
        if shutil.disk_usage(R).free<100_000_000_000:raise RuntimeError('disk reserve')
        if any(p.exitcode not in (None,0) for p in jobs):raise RuntimeError('child failed')
        return stable
    try:
        for i in range(count):
            time.sleep(1)
            while not sample():time.sleep(1)
            p=ctx.Process(target=worker,args=(i,ready,start,zero,result));p.start();jobs.append(p)
            while True:
                sample()
                try:
                    assert ready.get(timeout=.5)==i
                    break
                except queue.Empty:pass
            data['warmed']+=1
        zero.value=time.monotonic()+1;start.set()
        records=[]
        while len(records)<count:
            sample()
            try:records.append(result.get(timeout=.5))
            except queue.Empty:pass
        data.update(eligible=True,seconds=WINDOW,steps_per_hour=sum(x['steps'] for x in records)*3600/WINDOW,workers_detail=records)
    except MemoryError as e:data.update(eligible=False,reason=str(e))
    finally:
        for p in jobs:
            if p.is_alive():p.terminate()
        for p in jobs:p.join()
    return data

if __name__=='__main__':
    priority()
    out=R/'sweep-pressure-isolated';out.mkdir(exist_ok=True)
    rows=[]
    for n in (6,12,15):
        row=trial(n);rows.append(row)
        (out/f'{n}-workers.json').write_text(json.dumps(row,indent=2))
        print(time.ctime(),row,flush=True)
    (out/'selection.json').write_text(json.dumps({'workers':select_workers(rows),'policy':'pressure-v1'},indent=2))
