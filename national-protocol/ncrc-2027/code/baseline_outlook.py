"""Read-only poster timing scenarios. No convergence decisions."""
from pathlib import Path
from datetime import datetime, timezone
import json, csv, statistics, math, sys
from parity_panel import ROOT, sha
sys.path.insert(0,str(ROOT))
from ncrc_snapshot import CUTOFF

def outlook(st, slots):
    now=datetime.now(timezone.utc)
    root=ROOT/'pilot-runs'/'1.0.4'/st/'baseline'
    latest=max(root.glob('audits/*/decision.json'))
    d=json.loads(latest.read_text())
    diag=latest.with_name('diagnostics.csv')
    assert sha(diag)==d['diagnostics_sha256']
    protocol=json.loads(next((ROOT/'pilot-runs/1.0.4/CA/baseline/audits').glob('*/manifest.json')).read_text())['protocol']
    interval=protocol['plan_interval']
    cap=protocol['step_cap']
    heads=[]; rates=[]
    for i in range(8):
        folder=root/f'chain-{i}'
        receipts=sorted(folder.glob('[0-9]*/receipt.json'))
        head=receipts[-1]
        end=int(head.parent.name)
        assert json.loads(head.read_text())['end']==end
        heads.append(end)
        # Use the latest contiguous block of recent work only, omitting parked gaps.
        times=[]
        for p in reversed(receipts[-51:]):
            t=p.stat().st_mtime
            if now.timestamp()-t>12*3600 or (times and times[-1]-t>180):break
            times.append(t)
        if len(times)>=11:
            rates.append(round(3600*interval*(len(times)-1)/(times[0]-times[-1])))
    print(st,heads,'recent steps per worker-hour',rates)
    if not rates or d['status'] in ('frozen','stalled','did not converge'):return
    speed=statistics.median(rates)
    with diag.open() as f:
        rows=list(csv.DictReader(f))
    low=min(float(r[k]) for r in rows for k in ('bulk_ess','tail_ess') if r['classification']=='varying')
    projected=d['steps']*800/low
    print('ESS-only linear crossing',round(projected),'hours remaining',round((CUTOFF-now).total_seconds()/3600,1))
    target=d['steps'];hours=0
    while target<cap:
        target=min(cap,math.ceil(target*protocol['growth_ratio']/interval)*interval)
        required=sorted((max(0,target-step) for step in heads),reverse=True)
        loads=[0]*slots
        for n in required:loads[loads.index(min(loads))]+=n
        hours+=max(loads)/speed
        print('target',target,'modeled uninterrupted hours',round(hours,1))
        heads=[max(target,h) for h in heads]

if __name__=='__main__':
    for st,slots in [('OH',4),('FL',4),('FL',8)]:
        print('slots',slots)
        outlook(st,slots)
