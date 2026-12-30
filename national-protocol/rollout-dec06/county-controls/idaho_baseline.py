"""Run the enrolled Idaho baseline in the shared Mac slot on its 70 W adapter."""
import fcntl,json,os,plistlib,shutil,subprocess,sys,time
from pathlib import Path
here=Path(__file__).resolve().parent
national=here.parent.parent
release=here.parent/'surcharge-selection/reference-release'
sys.path[:0]=[str(release),str(national)]
import campaign
from mac_sweep import host_sample,priority
from pilot_queue import report
from protocol import P,schedule
from start_policy import installed
state='ID'
runs=national/'pilot-runs'
root=runs/P['version']/state/'baseline'
def power():
    battery=plistlib.loads(subprocess.check_output(['ioreg','-a','-r','-c','AppleSmartBattery']))[0]
    return battery.get('ExternalConnected') and battery.get('AdapterDetails',{}).get('Name','').strip()=='70W USB-C Power Adapter'
def run():
    priority()
    while True:
        with (national/'pilot-queue/mac-isolation.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            level,swap=host_sample();time.sleep(2);level2,swap2=host_sample()
            if power() and level==level2==1 and swap2<=swap and shutil.disk_usage(here).free>=100_000_000_000:
                history=campaign.history(root) if root.exists() else []
                if history and campaign.decide(history)[0] in ('frozen','stalled','did not converge'):return
                end=schedule()[len(history)]
                todo=[i for i in range(P['chains']) if not (root/f'chain-{i}'/f'{end:08d}'/'receipt.json').exists()]
                action='worker' if todo else 'audit'
                args=[action,state,'baseline',str(here/'bundles'),str(runs),'--end',str(end)]
                if todo:args+=['--chain',str(todo[0])]
                print('launch',*args,flush=True)
                p=subprocess.Popen([sys.executable,'-Bu',__file__,'stage',*args])
                keep=subprocess.Popen(['/usr/bin/caffeinate','-is','-w',str(p.pid)])
                shed=False
                try:
                    while p.poll() is None:
                        time.sleep(3)
                        if p.poll() is None and (not power() or host_sample()[0]!=1):
                            p.terminate();p.wait();shed=True
                    if not shed and p.returncode:raise RuntimeError(f'{action} exited {p.returncode}')
                    if action=='audit' and not shed:
                        rec=json.loads((root/'audits'/f'{end:08d}'/'decision.json').read_text())
                        report(runs,national.parent,state,'baseline',end,f'Idaho at {end}: {rec["status"]}, {rec["pass_count"]}/12 statistics passing.')
                finally:
                    if keep.poll() is None:keep.terminate();keep.wait()
                continue
        time.sleep(15)
if __name__=='__main__':
    if sys.argv[1:2]==['stage']:
        from mmap_entry import dispatch
        dispatch(sys.argv[2:])
    else:
        with (national/'pilot-queue/ID-baseline-104.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);run()
