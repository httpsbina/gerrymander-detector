"""Dispatch 1.0.3 NC using the measured Mac worker limit. Resume committed segments."""
import csv,fcntl,json,os,shutil,subprocess,sys,time
from pathlib import Path
from tempfile import NamedTemporaryFile
from datetime import datetime
R=Path(__file__).resolve().parent
N=R.parent
sys.path[:0]=[str(R/'monitor-deps'),str(N)]
import psutil
from protocol import P,schedule
from mac_sweep import priority,host_sample
V=P['version']
root=N/'pilot-runs'/V/'NC'
stop={'stalled','frozen','did not converge'}
def report(tier,message,end=None,count=None):
    with (N/'pilot-report.lock').open('a') as lk:
        fcntl.flock(lk,fcntl.LOCK_EX)
        with (N/'status.csv').open() as f:rows=list(csv.DictReader(f))
        for r in rows:
            if r['state']=='NC' and r['tier']==tier:
                r.update(protocol=V,status=message,enrollment='enrolled')
                if end is not None:r.update(steps=end,passing_statistics=count)
        with NamedTemporaryFile('w',dir=N,delete=False) as f:
            w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
        os.replace(f.name,N/'status.csv')
        with (N.parent/'HANDOFF.md').open('a') as f:f.write(f'\nNC {V} {tier} {datetime.now().astimezone().isoformat(timespec="minutes")} — {message}.\n')
def reserve():
    return shutil.disk_usage(N).free>=10**11
def run():
    s=R/'sweep-pressure/selection.json'
    while not s.exists():time.sleep(2)
    width=json.loads(s.read_text())['workers']
    if width is None:
        for t in P['tiers']:report(t,'paused; no tested concurrency sustained normal pressure')
        return
    if width not in (6,12,15):raise ValueError('Invalid sweep selection')
    with (N/'pilot-queue/NC.lock').open('a') as lk:
        fcntl.flock(lk,fcntl.LOCK_EX|fcntl.LOCK_NB)
        assert (N/'pilot-queue/NC.owner').read_text().strip()=='mac'
        priority()
        live={};failed=set()
        _,last_swap=host_sample()
        try:
            for end in schedule():
                tasks=[]
                for t in P['tiers']:
                    leaf=root/t/'audits'
                    audits=sorted(leaf.glob('*/decision.json'))
                    if t in failed or any(json.loads(p.read_text())['status'] in stop for p in audits) or (leaf/f'{end:08d}'/'decision.json').exists():continue
                    tasks.extend((t,'worker',c) for c in range(P['chains']) if not (root/t/f'chain-{c}'/f'{end:08d}'/'receipt.json').is_file())
                    tasks.append((t,'audit',None))
                if not tasks:continue
                announced=set()
                while tasks or live:
                    if not reserve():raise RuntimeError('disk reserve reached')
                    level,swap=host_sample()
                    can_add=level==1 and swap<=last_swap
                    last_swap=swap
                    if level!=1 and live:
                        active=next((p for p in reversed(live) if p.poll() is None),None)
                        if active is not None:
                            job=live.pop(active)
                            active.terminate();active.wait()
                            tasks.insert(0,job)
                            print(datetime.now(),'shed',job,'pressure',level,flush=True)
                            time.sleep(2)
                            continue
                    for proc,(t,action,c) in list(live.items()):
                        rc=proc.poll()
                        if rc is None:continue
                        del live[proc]
                        if rc:
                            failed.add(t);report(t,f'paused; {action} {c} exited {rc} at target {end}')
                            tasks=[job for job in tasks if job[0]!=t]
                        elif action=='audit':
                            leaf=root/t/'audits'/f'{end:08d}'
                            rec=json.loads((leaf/'decision.json').read_text())
                            with (leaf/'diagnostics.csv').open() as f:declines=[r['metric'] for r in csv.DictReader(f) if r['ess_decline']=='True']
                            report(t,f"{rec['status']}, {end} steps per chain; ESS declines {', '.join(declines) or 'none'}",end,rec['pass_count'])
                    if can_add and len(live)<width:
                        for i,(t,action,c) in enumerate(tasks):
                            if action=='audit' and any(j[0]==t for j in live.values()):continue
                            if action=='audit' and any(j[0]==t and j[1]=='worker' for j in tasks):continue
                            cmd=[sys.executable,'-Bu',str(N/'campaign.py'),action,'NC',t,str(N/'pilot-data'),str(N/'pilot-runs'),'--end',str(end)]
                            if c is not None:cmd+=['--chain',str(c)]
                            proc=subprocess.Popen(cmd,cwd=N)
                            live[proc]=tasks.pop(i)
                            if t not in announced:report(t,f'running toward {end} per chain at shared worker limit {width}');announced.add(t)
                            print(datetime.now(),t,action,c,end,proc.pid,flush=True)
                            break
                    time.sleep(.5)
        except Exception as exc:
            for t in {t for t,_,_ in live.values()}:report(t,f'paused; {exc}')
            raise
        finally:
            for p in live:
                if p.poll() is None:p.terminate()
            for p in live:p.wait()
if __name__=='__main__':run()
