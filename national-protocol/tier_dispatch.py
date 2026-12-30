"""Rebuild the tier-wise selection evidence and dispatch from independent starts."""
import fcntl
import json
import sys
import time
import subprocess
import os
from pathlib import Path

import surcharge_live as live
from protocol import digest
from surcharge_selection import PREVIOUS, ROOT, powered, priority
from state_capacity import host_slot

RELEASE=ROOT/'tier-release'
sys.path.insert(0,str(RELEASE))
from tier_selection import decide

def selection():
    config=json.loads((RELEASE/'protocol.json').read_text())
    rows=[]
    for w,states in config['completed_selection_states'].items():
        for state in states:
            old=state in ('NC','AL') and w in ('0.25','0.75')
            base=(PREVIOUS if old else ROOT)/state/w
            counts=[0,0]; pins=[]
            for i in range(config['chains']):
                p=base/f'chain-{i}'/('shares.json' if old else 'occupancy.json')
                r=json.loads(p.read_text())
                if (state,float(w),i,2500,digest(p.parent/'00003000/receipt.json'))!=(r['state'],r['weight'],r['chain'],r['retained'],r['head']):
                    raise ValueError(f'Unexpected terminal receipt {p}')
                counts[0]+=r['compact'] if old else r['hits']['compactness']
                counts[1]+=r['county'] if old else r['hits']['counties']
                pins.append(digest(p))
            rows.append(dict(state=state,weight=float(w),retained=20000,compactness=counts[0],counties=counts[1],chains=pins))
    return dict(**decide(rows,config),rows=rows,release=digest(RELEASE/'release.json'))

def main():
    lock=selection()
    live.publish(ROOT/'tier-selection.json',lock)
    weight=lock['weight']
    if weight is None:return
    priority()
    live.RELEASE=RELEASE
    cohorts=[]
    for state in ('NC','AL','RI'):
        if state=='RI':
            while not all((ROOT/state/str(weight)/f'chain-{i}/occupancy.json').exists() for i in range(8)):
                time.sleep(10)
        by_tier=live.starts(state,weight)
        for tier,records in by_tier.items():
            if len(records)!=8:
                print(state,tier,'held: independent qualifying starts',len(records),flush=True)
                continue
            root=live.RUNS/'1.0.4'/state/tier
            root.mkdir(parents=True,exist_ok=True)
            live.publish(root/'selection.json',lock)
            live.publish(root/'start-set.json',dict(state=state,tier=tier,weight=weight,starts=records))
            cohorts.append((state,tier))
    while cohorts:
        pending=[]
        for state,tier in cohorts:
            while not powered():time.sleep(15)
            with host_slot():
                keep=subprocess.Popen(['/usr/bin/caffeinate','-is','-w',str(os.getpid())])
                try:
                    if live.batch(state,tier):pending.append((state,tier))
                finally:
                    keep.terminate();keep.wait()
        cohorts=pending
if __name__=='__main__':
    with (ROOT/'production-controller.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        main()
