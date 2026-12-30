"""Serialize state calibration and initial dispatch to avoid cross-state contention."""
import csv
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime

out=Path(__file__).resolve().parent
root=out.parents[1]
sys.path.insert(0,str(root))
from mac_sweep import priority,host_sample
from state_capacity import save

def note(text):
    print(datetime.now().astimezone().isoformat(timespec='seconds'),text,flush=True)
    with (root/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        with (root.parent/'HANDOFF.md').open('a') as f:f.write(f'\n{datetime.now().astimezone().isoformat(timespec="minutes")} {text}\n')
    print('PA inbox:',sorted(p.name for p in (root/'pilot-inputs/PA').iterdir()),flush=True)

def status(state,message):
    with (root/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        table=root/'status.csv'
        with table.open() as f:
            reader=csv.DictReader(f); fields=reader.fieldnames; rows=list(reader)
        for r in rows:
            if r['state']==state and r['enrollment']=='enrolled' and not any(t in r['status'] for t in ['frozen','stalled','did not converge']):
                r['status']=message
        temp=table.with_suffix('.tmp')
        with temp.open('w') as f:
            writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
        temp.replace(table)

def launch(args,log,shed):
    level,swap=host_sample()
    for _ in range(180):
        time.sleep(1)
        level,new=host_sample()
        if level==1 and new<=swap:break
        swap=new
    else:raise RuntimeError('No normal-pressure, stable-swap start in 3 minutes')
    if shutil.disk_usage(root).free<100_000_000_000:raise OSError('Disk reserve')
    with log.open('a') as f:
        p=subprocess.Popen([sys.executable,'-Bu',*map(str,args)],cwd=root,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            while p.poll() is None:
                time.sleep(.5)
                if shed and host_sample()[0]!=1:raise RuntimeError('Kernel pressure warning; isolated workload shed')
                if shutil.disk_usage(root).free<100_000_000_000:raise OSError('Disk reserve')
            if p.returncode:raise RuntimeError(f'{args[0]} exited {p.returncode}: {log.name}')
        finally:
            if p.poll() is None:
                os.killpg(p.pid,signal.SIGTERM);p.wait()

def main():
    priority()
    with (out/'idle-5min.csv').open() as f:rows=list(csv.DictReader(f))
    if (float(rows[-1]['elapsed_s'])<300 or any(r['kernel_level']!='1' or r['project_workers']!='0' for r in rows)):
        raise RuntimeError('Five-minute zero-worker baseline did not pass')
    passed=[]
    for st in ('RI','NC','AL','TX-engineering'):
        folder=out/st
        folder.mkdir(exist_ok=True)
        if st=='TX-engineering':
            try:launch([out/'measure_tx.py'],folder/'original-memory.log',False)
            except RuntimeError as exc:note(f'Original TX memory profile incomplete: {exc}.')
        try:
            validate=folder/'matched.json'
            if not validate.exists():
                launch(['compact_runtime.py',st,folder/'bundle','--validate',validate],folder/'validation.log',True)
            result=json.loads(validate.read_text())
            note(f"{st} validated {result['draws']} matched proposals. Receipt {validate.relative_to(root)}.")
            if st!='TX-engineering':status(st,'enrolled; state-specific compact benchmark running')
            counts=[6,12,15] if st=='TX-engineering' else [1,4,8,12,15]
            launch(['state_capacity.py',st,*counts,'--bundle',folder/'bundle'],folder/'sweep.log',False)
            selection=json.loads((folder/'compact/selection.json').read_text())
            width=selection['workers']
            note(f"{st} compact sweep finished. Selected width {width}.")
            if not width:
                if st!='TX-engineering':status(st,'enrolled; no qualifying state-specific compact worker count')
            elif st!='TX-engineering':
                launch(['compact_dispatch.py','first-batch',st],folder/'dispatch.log',False)
                status(st,f'enrolled; initial compact dispatch at width {width}; queued for next wave')
                passed.append(st)
        except (OSError,RuntimeError,ValueError) as exc:
            note(f'{st} blocked: {exc}. See {folder.relative_to(root)}.')
            with (root/'REVIEW_QUEUE.md').open('a') as f:f.write(f'\n- {st} compact rollout: {exc}. Inspect logs under {folder.relative_to(root)} before retry.\n')
            if st!='TX-engineering':status(st,'enrolled; compact rollout blocked; see state-capacity log')
    save(out/'dispatch-order.json',dict(states=passed))
    while passed:
        next_round=[]
        for st in passed:
            try:
                launch(['compact_dispatch.py','wave',st],out/st/'dispatch.log',False)
                from campaign import history, decide
                from protocol import P
                tiers=[history(root/'pilot-runs'/P['version']/st/t) for t in P['tiers']]
                if any(not h or decide(h)[0] not in ('stalled','frozen','did not converge') for h in tiers):next_round.append(st)
            except Exception as exc:note(f'{st} wave halted: {exc}.')
        passed=next_round

if __name__=='__main__':
    with (out/'pilot-host.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        main()
