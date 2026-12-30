"""Finish each eligible selection cell and hand its receipts to constrained production."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parent/'rollout-dec06/surcharge-selection'


def log_review(s,w,error):
    from pilot_queue import atomic_text
    from protocol import HERE
    record=dict(state=s,weight=w,error=str(error),log=str(ROOT/s/str(w)),time=time.ctime())
    atomic_text(ROOT/f'hold-{s}-{w}.json',json.dumps(record,indent=2))
    text=f'\nSurcharge selection {s} at {w} requires review after three attempts. See {record["log"]} and hold-{s}-{w}.json. Resume after correcting the recorded cause.\n'
    with (HERE/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        with (HERE/'REVIEW_QUEUE.md').open('a') as f:f.write(text)
        with (HERE.parent/'HANDOFF.md').open('a') as f:f.write(text)


def run():
    from surcharge_selection import powered,priority,run_wave,host_slot
    from adaptive_surcharge import STATES,WEIGHTS,cells,cell
    from pilot_queue import atomic_text
    from datetime import datetime
    from zoneinfo import ZoneInfo
    priority()
    rows=[]
    weight=None
    held=[]
    for w in WEIGHTS:
        group=[]
        for state in cells(w):
            if w>=0.75 and not (w==0.75 and state in ('NC','AL')):
                hold=ROOT/f'hold-{state}-{w}.json'
                if hold.exists():
                    held.append((state,w))
                    continue
                if all((ROOT/state/str(w)/f'chain-{i}/occupancy.json').exists() for i in range(8)):
                    group.append(cell(state,w))
                    continue
                for attempt in range(3):
                    while not powered():time.sleep(15)
                    if datetime.now(ZoneInfo('America/New_York')).strftime('%Y%m%d%H%M')>='202612080830':
                        print(time.ctime(),'cutoff; queued',state,w,flush=True)
                        return
                    print(time.ctime(),state,w,'dispatch',flush=True)
                    try:
                        with host_slot():
                            power=subprocess.Popen(['/usr/bin/caffeinate','-is','-w',str(os.getpid())])
                            try:run_wave(state,w)
                            finally:power.terminate();power.wait()
                        print(time.ctime(),state,w,'complete',flush=True)
                        break
                    except Exception as error:
                        if attempt==2:
                            log_review(state,w,error)
                            break
                        print(time.ctime(),repr(error),flush=True)
                if hold.exists():
                    held.append((state,w))
                    continue
            group.append(cell(state,w))
        rows.extend(group)
        if len(group)==len(STATES) and all(r['both']>=1000 for r in group):
            weight=w
            break
        if not any(r['both']<1000 for r in group):
            print(time.ctime(),'selection pending unresolved trials',held,flush=True)
            return
    if held:
        print(time.ctime(),'selection evidence requires review',held,flush=True)
        return
    atomic_text(ROOT/'selection.json',json.dumps(dict(weight=weight,rows=rows),indent=2))
    print(time.ctime(),'selected',weight,flush=True)
    if weight is None:return
    while not powered():time.sleep(15)
    if datetime.now(ZoneInfo('America/New_York')).strftime('%Y%m%d%H%M')>='202612080830':return
    with host_slot():
        power=subprocess.Popen(['/usr/bin/caffeinate','-is','-w',str(os.getpid())])
        try:run_wave('RI',weight)
        finally:power.terminate();power.wait()
    os.execv(sys.executable,[sys.executable,'-Bu',str(Path(__file__).with_name('surcharge_live.py'))])


if __name__=='__main__':
    with (ROOT/'selection-controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        run()
