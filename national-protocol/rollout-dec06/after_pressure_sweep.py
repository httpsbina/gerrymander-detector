"""Publish the isolated benchmark and hand a qualifying cohort to the normal Mac queue."""
import os,sys,time,json,shutil
from pathlib import Path
r=Path(__file__).resolve().parent
n=r.parent
sys.path.insert(0,str(n))
source=r/'sweep-pressure-isolated'
while not (source/'selection.json').is_file():time.sleep(2)
from pilot_queue import available,atomic_text
from nc_dispatch import report
selection=json.loads((source/'selection.json').read_text())
assert selection['policy']=='pressure-v1'
for path in [*source.glob('*-workers.json'),source/'selection.json']:
    atomic_text(n/'mac-sweep'/path.name,path.read_text())
width=selection['workers']
if width:
    for tier in ('baseline','compactness','counties'):
        report(tier,f'dispatched at shared limit {width} with normal-pressure and swap guards')
    available(n/'pilot-data',n/'pilot-runs',n/'pilot-queue',width,n.parent,'mac')
else:
    for tier in ('baseline','compactness','counties'):
        report(tier,'paused; no tested cohort completed the full window under normal kernel pressure')
