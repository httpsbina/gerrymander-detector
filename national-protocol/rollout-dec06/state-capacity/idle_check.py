"""Measure idle host pressure with a process inventory at each sample."""
import csv
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import time

dest=Path(__file__).resolve().parent
sys.path.insert(0,str(dest.parents[1]))
from mac_sweep import host_sample

def processes():
    # Use separate listings: executable paths and argv can contain spaces.
    args=subprocess.check_output(['ps','-axo','pid=,args='],text=True)
    patterns=('state_capacity.py','campaign.py worker','compact_runtime.py','measure_tx.py','pressure_sweep_staged.py','mac_sweep.py','nc_dispatch.py','after_pressure_sweep.py','pilot_queue.py','mac_pilot_controller.py')
    workers=[]
    for line in args.splitlines():
        pid,_,cmd=line.strip().partition(' ')
        words=cmd.split()
        if not words or not any('python' in word.lower() for word in words[:1]):continue
        if any(pattern in cmd for pattern in patterns):workers.append(int(pid))
        elif 'gerrymander-detector/.venv/science/' in cmd and 'multiprocessing.spawn' in cmd:workers.append(int(pid))
    names=subprocess.check_output(['ps','-axo','pid=,ppid=,rss=,comm='],text=True)
    rows=[]
    for line in names.splitlines():
        pid,ppid,rss,name=line.strip().split(None,3)
        rows.append(dict(pid=int(pid),parent=int(ppid),rss_kib=int(rss),executable=Path(name).name))
    return workers,sorted(rows,key=lambda r:r['rss_kib'],reverse=True)[:8]

start=time.monotonic()
with (dest/'idle-5min.csv').open('x') as f:
    writer=csv.writer(f)
    writer.writerow(['local_time','elapsed_s','kernel_level','swap_used_bytes','project_workers'])
    worst=0
    while True:
        workers,top=processes()
        if workers:raise RuntimeError(f'Project workers present: {workers}')
        level,swap=host_sample()
        elapsed=time.monotonic()-start
        worst=max(worst,level)
        now=datetime.now().astimezone().isoformat(timespec='seconds')
        writer.writerow([now,round(elapsed,3),level,swap,len(workers)])
        f.flush()
        if level!=1 or elapsed>=300:
            (dest/'idle-top.json').write_text(json.dumps(dict(time=now,level=level,top=top),indent=2))
        if elapsed>=300:break
        time.sleep(min(5,300-elapsed))
print('peak pressure',worst)
