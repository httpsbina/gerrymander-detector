"""Record original Texas timing-fixture peak RSS and post-warm-up RSS samples."""
import json
import resource
import statistics
import sys
import tempfile
import time
from pathlib import Path

dest=Path(__file__).resolve().parent
root=dest.parents[1]
sys.path[:0]=[str(root),str(root/'rollout-dec06/monitor-deps')]
from mac_sweep import priority,host_sample
import psutil
from campaign import run_chain
from time_texas import inputs

priority()
level,swap=host_sample()
time.sleep(1)
current,new_swap=host_sample()
if level!=1 or current!=1 or new_swap>swap:raise SystemExit('unsafe to launch')
samples=[]
process=psutil.Process()
started=time.monotonic()
out=dict(state='TX',tier='baseline',loader='original engineering fixture',steady_steps=[105,200])
def persist():
    steady=[rss for step,rss in samples if step>100]
    out.update(steps=samples[-1][0] if samples else 0,
               peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
               steady_median_rss_bytes=statistics.median(steady) if len(steady)==20 else None,
               steady_range_bytes=[min(steady),max(steady)] if len(steady)==20 else None,
               rss_samples=samples,elapsed_seconds=time.monotonic()-started)
    tmp=dest/'tx-worker-memory.tmp'
    tmp.write_text(json.dumps(out,indent=2))
    tmp.replace(dest/'tx-worker-memory.json')
data,_=inputs()
def mark(phase,step):
    if phase=='logging' and step%5==0:
        samples.append([step,process.memory_info().rss])
        persist()
        if host_sample()[0]!=1:raise RuntimeError('warning pressure')
try:
    with tempfile.TemporaryDirectory() as tmp:
        run_chain(Path(tmp),data,{'engineering':True},'baseline',0,200,mark)
except Exception as error:
    out['interruption']=str(error)
    raise
finally:persist()
