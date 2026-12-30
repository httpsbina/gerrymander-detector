"""Read-only review of the local poster queue, including paused chains."""
from pathlib import Path
import csv, collections, fcntl, hashlib, json, time
n=Path(__file__).resolve().parents[2]
c=n/'rollout-dec06/county-controls'
def read(p):
    return json.loads(p.read_text())
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def verify(q):
    r=read(q)
    if r['end']>100:
        assert sha(q.parent.parent/f"{r['end']-100:08d}/receipt.json")==r['parent'],q
    for k,v in r['files'].items():
        assert sha(q.with_name(k))==v,q
if (c/'all-pairs-exhausted.json').exists():
    raise SystemExit('GLOBAL STOP')
s=read(c/'parallel-status.json')
print(s['time'],collections.Counter(tuple(w['job'][:2]) for w in s['workers']),s['blocked_chains'],s['failed'],len(s['parked']),round(time.time()-(c/'pilot-charge-samples.jsonl').stat().st_mtime))
print(s['battery'],s['power_mode'],s['pressure'],s['swap_bytes'],s['ramp_hold'])
for lock in (n/'pilot-queue/parallel-pilot.lock',c/'pilot-charge.lock'):
    with lock.open() as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);print('unlocked',lock)
        except BlockingIOError:print('held',lock)
for w in s['workers']+s['parked']:
    st,t,i,end=w['job']
    if i is None:continue
    root=n/f'pilot-runs/1.0.4/{st}/{t}' if t!='feasibility' else c.parent/'state-feasibility'/st
    q=max((root/f'chain-{i}').glob('[0-9]*/receipt.json'),default=None)
    if not q:print('starting',w);continue
    verify(q)
    if w in s['workers']:print(st,t,i,int(q.parent.name),round(time.time()-q.stat().st_mtime))
for st in ('UT','TN','MI'):
    trial=c.parent/'state-feasibility'/st
    if not (trial/'result.json').exists():continue
    result=read(trial/'result.json')
    assert result['retained']==20000 and result['identity']['weight']==0.75
    for t,decision in result['tiers'].items():
        print(st,t,decision['hits'],decision['status'])
        assert (decision['hits']<1000)==(decision['status']=='infeasible')
        if decision['status']!='qualified':continue
        root=n/f'pilot-runs/1.0.4/{st}'/t
        starts=read(root/'start-set.json')['starts']
        assert sorted(x['chain'] for x in starts)==list(range(8))
        if st=='MI':
            assert len({tuple(x['labels']) for x in starts})==8
            for x in starts:
                source=trial/f"chain-{x['chain']}"
                q=read(source/'qualifying.json')
                assert q['head']==sha(source/'00003000/receipt.json')
                assert q['identity']==result['identity'] and q['retained']==2500
                assert q['starts'][t]==x
        assert sha(root/'start-set.json')==read(c/f'mmap-bundles/{st}/{t}-verified.json')['identity']['start_set_sha256']
with (n/'pilot-report.lock').open('a') as lock:
    fcntl.flock(lock,fcntl.LOCK_EX)
    rows=list(csv.DictReader((n/'status.csv').open()))
    for x in rows:
        st,t=x['state'],x['tier'];v='1.0.3' if st in ('NC','RI','AL') and t=='baseline' else '1.0.4'
        root=n/f'pilot-runs/{v}/{st}/{t}'
        files=sorted(root.glob('audits/*/decision.json'))
        for q in files:
            if time.time()-q.stat().st_mtime>7800 and q!=files[-1]:continue
            d=read(q); f=q.with_name('diagnostics.csv');assert sha(f)==d['diagnostics_sha256']
            if q==files[-1] and (str(d['pass_count'])!=x['passing_statistics'] or str(d['steps'])!=x['steps']):print('mismatch',st,t,x['status'])
            if time.time()-q.stat().st_mtime<7800:
                di=list(csv.DictReader(f.open()))
                print('audit',st,t,d['status'],d['pass_count'],d['steps'],d.get('projected_stall_criteria'),[x['metric'] for x in di if x['ess_decline']=='True'])
                assert len(d['chain_heads'])==8
                for i,h in enumerate(d['chain_heads']):
                    head=root/f'chain-{i}'/q.parent.name/'receipt.json'
                    assert sha(head)==h
                    verify(head)
for p in (n/'pilot-runs/1.0.4').glob('*/*/chain-*/pair-events/*.json'):
    if time.time()-p.stat().st_mtime<7800:print(p)
