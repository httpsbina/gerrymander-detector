"""Select the fastest eligible Texas worker count in synchronized 20-minute windows."""
import argparse
import json
import multiprocessing as mp
import os
from pathlib import Path
import platform
import queue
import re
import resource
import subprocess
from tempfile import TemporaryDirectory
import time
import shutil

WINDOW = 1200
MIN_FREE = 4*1024**3


def priority():
    import ctypes
    nice=os.getpriority(os.PRIO_PROCESS,0)
    qos=ctypes.CDLL(None).qos_class_self()
    process_background=os.getpriority(4,0)
    if nice!=0 or qos==9 or process_background!=0:
        raise RuntimeError("Mac worker requires nice 0 and foreground scheduling policy")
    return {"nice":nice,"qos_class":qos,"darwin_background":process_background}


def host_sample():
    """Return kernel pressure and swap in bytes, sampled together."""
    raw=subprocess.check_output(["/usr/sbin/sysctl","kern.memorystatus_vm_pressure_level","vm.swapusage"],text=True)
    level=re.search(r"pressure_level:\s*(\d+)",raw)
    used=re.search(r"used\s*=\s*([\d.]+)([KMGT]?)",raw)
    if not level or not used:raise RuntimeError(f"Unreadable macOS memory metrics: {raw}")
    return int(level[1]),round(float(used[1])*1024**(" KMGT".index(used[2] or " ")))


def guarded_workers(commands,limit,disk_path):
    """Resume shed jobs through the regular checkpoint-validating entry point."""
    pending=list(commands)
    running={}
    _,previous=host_sample()
    try:
        while pending or running:
            time.sleep(1)
            level,swap=host_sample()
            can_launch=level==1 and swap<=previous
            previous=swap
            if shutil.disk_usage(disk_path).free<100_000_000_000:raise OSError("disk reserve below 100 GB")
            for proc in list(running):
                code=proc.poll()
                if code is not None:
                    cmd=running.pop(proc)
                    if code:raise subprocess.CalledProcessError(code,cmd)
            if level!=1 and running:
                proc=next(reversed(running))
                pending.insert(0,running.pop(proc))
                proc.terminate();proc.wait()
            elif can_launch and pending and len(running)<limit:
                cmd=pending.pop(0)
                running[subprocess.Popen(cmd)]=cmd
    finally:
        for proc in running:
            if proc.poll() is None:proc.terminate()
        for proc in running:proc.wait()


def worker(index,ready,start,shared_start,results):
    from campaign import run_chain
    from time_texas import inputs
    policy=priority()
    data,_=inputs()
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        # Timing workers have independent seeds, including workers beyond eight.
        run_chain(root,data,{"engineering":True},"baseline",index,100)
        ready.put(index)
        start.wait()
        t0=shared_start.value
        time.sleep(max(0,t0-time.monotonic()))
        steps=0
        class Finished(Exception):pass
        def mark(phase,step):
            nonlocal steps
            if time.monotonic()>=t0+WINDOW:raise Finished()
            if phase=="logging":steps+=1
        try:
            run_chain(root,data,{"engineering":True},"baseline",index,1000000,mark)
        except Finished:pass
        results.put({"worker":index,"steps":steps,**policy,"peak_rss_bytes":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss})


def sweep(count):
    ctx=mp.get_context("spawn")
    ready,results=ctx.Queue(),ctx.Queue()
    start=ctx.Event()
    t0=ctx.Value("d",0)
    jobs=[ctx.Process(target=worker,args=(i,ready,start,t0,results)) for i in range(count)]
    level,prior_swap=host_sample()
    initial_swap=prior_swap
    peak=level
    samples=0
    def check():
        nonlocal prior_swap,peak,samples
        level,swap=host_sample()
        peak=max(peak,level);samples+=1
        growing=swap>prior_swap
        prior_swap=swap
        if level!=1:raise MemoryError(f"kernel pressure {level}")
        if shutil.disk_usage(Path(__file__).parent).free<100_000_000_000:raise OSError("disk reserve below 100 GB")
        if any(j.exitcode not in (None,0) for j in jobs):raise RuntimeError("Benchmark worker failed")
        return not growing
    try:
        for job in jobs:
            time.sleep(1)
            while not check():time.sleep(1)
            job.start()
        reported=set()
        while len(reported)<count:
            check()
            try:reported.add(ready.get(timeout=.2))
            except queue.Empty:pass
        t0.value=time.monotonic()+1
        start.set()
        time.sleep(max(0,t0.value-time.monotonic()))
        memory=[]
        while time.monotonic()<t0.value+WINDOW:
            check()
            memory.append(peak)
            time.sleep(min(1,max(0,t0.value+WINDOW-time.monotonic())))
        records=[]
        while len(records)<count:
            check()
            try:records.append(results.get(timeout=2))
            except queue.Empty:pass
        for j in jobs:j.join()
        return dict(workers=count,seconds=WINDOW,steps_per_hour=sum(r["steps"] for r in records)*3600/WINDOW,
                    policy="pressure-v1",peak_pressure=peak,samples=samples,initial_swap_bytes=initial_swap,final_swap_bytes=prior_swap,memory_samples=len(memory),workers_detail=sorted(records,key=lambda r:r["worker"]))
    except MemoryError as exc:
        return dict(workers=count,eligible=False,policy="pressure-v1",peak_pressure=peak,samples=samples,initial_swap_bytes=initial_swap,final_swap_bytes=prior_swap,reason=str(exc))
    finally:
        for j in jobs:
            if j.is_alive():j.terminate()
        for j in jobs:
            if j.pid:j.join()


def select_workers(results):
    eligible=[r for r in results if r.get("policy")=="pressure-v1" and r.get("eligible",True) and r["peak_pressure"]==1 and r.get("seconds")==WINDOW]
    return max(eligible,key=lambda r:r["steps_per_hour"])["workers"] if eligible else None


def main(output):
    if platform.system()!="Darwin":raise RuntimeError("Mac benchmark requires Darwin")
    priority()
    output.mkdir(parents=True,exist_ok=True)
    results=[]
    for count in (6,12,15):
        file=output/f"{count}-workers.json"
        if not file.exists() or json.loads(file.read_text()).get("policy")!="pressure-v1":
            result=sweep(count)
            tmp=file.with_suffix(".tmp")
            tmp.write_text(json.dumps(result,indent=2));tmp.replace(file)
        results.append(json.loads(file.read_text()))
    selected=select_workers(results)
    (output/"selection.json").write_text(json.dumps(dict(workers=selected,policy="pressure-v1"),indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    main(parser.parse_args().output)
