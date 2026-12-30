"""Dispatch California's enrolled baseline only after the higher-priority pilot work clears."""
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

R=Path(__file__).resolve().parent
N=R.parent
RELEASE=R/'surcharge-selection/release-src'
sys.path[:0]=[str(RELEASE),str(N)]
import campaign
from mac_sweep import host_sample,priority
from protocol import P,digest,schedule
from pilot_queue import atomic_text,report
from start_policy import installed

ET=ZoneInfo('America/New_York')
CUTOFF=datetime(2026,12,8,8,30,tzinfo=ET)
Q=N/'pilot-queue/CA-baseline-104.json'
TERMINAL={'frozen','stalled','did not converge'}

sys.path.insert(0,str(R/'county-controls'))
from adapter_grace import AdapterGrace
from inherited_stage import InheritedStage

def power_sample():
    data=subprocess.check_output(['/usr/sbin/ioreg','-a','-r','-c','AppleSmartBattery'])
    battery = plistlib.loads(data)[0]
    return bool(battery.get('ExternalConnected') and
                battery.get('AdapterDetails', {}).get('Name', '').strip() == '70W USB-C Power Adapter'), int(battery['CurrentCapacity'])

def on_ac():
    return power_sample()[0]

def ready():
    file=R/'surcharge-selection/selection.json'
    if not file.exists():
        from overnight_selection_evidence import elimination_evidence
        negative=elimination_evidence(R)
        if negative is None:return False
        decision=file.with_name('no-qualifying-weight.json')
        if decision.exists():
            if json.loads(decision.read_text())!=negative:raise ValueError('Changed elimination evidence')
        else:atomic_text(decision,json.dumps(negative,indent=2)+'\n')
        return True
    selection=json.loads(file.read_text())
    subprocess.run([sys.executable,'-B','-c',
                    "import json,sys; from locked_method import select; s=json.load(sys.stdin); sys.exit(0 if select(s['rows'])==s['weight'] else 1)"],
                   cwd=R/'surcharge-selection/adaptive-release',input=json.dumps(selection),text=True,check=True)
    if selection['weight'] is None:return True
    for s in ('RI','NC','AL'):
        for tier in ('compactness','counties'):
            history=campaign.history(N/'pilot-runs/1.0.4'/s/tier)
            if not history or campaign.decide(history)[0] not in TERMINAL:return False
    return True

def stage_worker(args):
    sys.path.insert(0,str(R/'county-controls'))
    from mmap_entry import dispatch
    dispatch(args)


def run(resume=False):
    priority()
    job=json.loads(Q.read_text())
    enrollment=json.loads(Path(job['enrollment_receipt']).read_text())
    if (enrollment['identity']['inputs']['controls.json']!=job['controls_sha256'] or digest(Path(job['data'])/'CA/controls.json')!=job['controls_sha256'] or digest(RELEASE/'states/CA.json')!=job['config_sha256']):
        raise ValueError('Changed queue identity')
    root=Path(job['runs'])/P['version']/'CA/baseline'
    adapter=AdapterGrace()
    if job.get('pid') and job.get('status')=='running':
        action=job['action'];end=job['end'];chain=job['chain']
        extra=['--chain',str(chain)] if action=='worker' else []
        args=[sys.executable,'-Bu',str(Path(__file__).resolve()),'stage',action,'CA','baseline',job['data'],job['runs'],*extra,'--end',str(end)]
        receipt=root/(f'chain-{chain}/{end:08d}/receipt.json' if action=='worker' else f'audits/{end:08d}/decision.json')
        stage=InheritedStage.find(job['pid'],args,receipt)
        if stage:
            while stage.poll() is None:
                if adapter.should_stop(*power_sample(),time.monotonic()) or host_sample()[0]!=1:
                    stage.terminate();stage.wait();break
                time.sleep(3)
    if (N/'pilot-queue/CA-parallel-dispatch').exists():
        job.update(status='managed by parallel scheduler',pid=None)
        atomic_text(Q,json.dumps(job,indent=2)+'\n')
        return
    while resume or datetime.now(ET)<CUTOFF:
        if not resume and not ready():time.sleep(30);continue
        if not on_ac():time.sleep(3);continue
        with (N/'pilot-queue/mac-isolation.lock').open('a') as machine:
            try:fcntl.flock(machine,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:time.sleep(20);continue
            history=campaign.history(root)
            if history and campaign.decide(history)[0] in TERMINAL:return
            end=schedule()[len(history)]
            todo=[i for i in range(P['chains']) if not (root/f'chain-{i}'/f'{end:08d}'/'receipt.json').exists()]
            action='worker' if todo else 'audit'
            extra=['--chain',str(todo[0])] if todo else []
            level,swap=host_sample();time.sleep(2);new,after=host_sample()
            if level!=1 or new!=1 or after>swap or not on_ac() or shutil.disk_usage(R).free<100_000_000_000:
                time.sleep(30);continue
            if not resume and datetime.now(ET)>=CUTOFF:return
            root.mkdir(parents=True,exist_ok=True)
            with (root/'overnight-service.log').open('a') as log:
                command=[sys.executable,'-Bu',str(Path(__file__).resolve()),'stage',action,'CA','baseline',job['data'],job['runs'],*extra,'--end',str(end)]
                if not on_ac():continue
                adapter.should_stop(True,100,time.monotonic())
                p=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT)
                keep=subprocess.Popen(['/usr/bin/caffeinate','-is','-w',str(p.pid)])
                job.update(status='running',pid=p.pid,action=action,end=end,chain=todo[0] if todo else None)
                atomic_text(Q,json.dumps(job,indent=2)+'\n')
                shed=False
                try:
                    while p.poll() is None:
                        time.sleep(3)
                        if p.poll() is None and (adapter.should_stop(*power_sample(),time.monotonic()) or host_sample()[0]!=1):
                            p.terminate();p.send_signal(signal.SIGCONT);p.wait();shed=True
                finally:
                    if keep.poll() is None:keep.terminate()
                    keep.wait()
                if shed:continue
                if p.returncode:raise RuntimeError(f'California {action} failed, see {log.name}')
            if action=='audit':
                receipt=json.loads((root/'audits'/f'{end:08d}'/'decision.json').read_text())
                message=f"CA baseline at {end:,}: {receipt['status']}, {receipt['pass_count']}/12 statistics passing."
                report(Path(job['runs']),N.parent,'CA','baseline',end,message)
                if receipt['status'] in TERMINAL:
                    job.update(status=receipt['status'],pid=None)
                    atomic_text(Q,json.dumps(job,indent=2)+'\n')
                    return

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='stage':stage_worker(sys.argv[2:])
    else:
        with (N/'pilot-queue/CA-baseline-104.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            run(resume=sys.argv[1:]==['resume'])
