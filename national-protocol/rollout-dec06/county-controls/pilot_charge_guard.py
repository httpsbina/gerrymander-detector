"""Throttle only PEAK sampling processes while the dedicated 70 W adapter is connected."""
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import plistlib
import signal
import subprocess
import time
import psutil
import re
from adapter_grace import AdapterGrace

HERE=Path(__file__).resolve().parent
NATIONAL=HERE.parent.parent
def sampling(proc):
    if not proc.name().lower().startswith('python'):return False
    args=proc.cmdline()[1:]
    for i,arg in enumerate(args):
        if not arg.endswith('.py'):continue
        script=(Path(proc.cwd())/arg).resolve()
        if not script.is_relative_to(NATIONAL):return False
        tail=args[i+1:]
        if script==NATIONAL/'surcharge_selection.py':return len(tail)==4 and tail[2].isdigit()
        if script.name=='locked_method.py':return len(tail)==7 and tail[4].isdigit()
        if script==HERE/'tx_pilot.py':return len(tail)==4 and tail[0]=='stage' and tail[-1].isdigit()
        if script.name in ('idaho_baseline.py','overnight_baseline_queue.py'):return tail[:2]==['stage','worker']
        if script.name=='campaign.py':return tail[:1]==['worker']
        return False
    return False

def log(**fields):
    print(json.dumps({'time':datetime.now(timezone.utc).isoformat(),**fields}),flush=True)

def monitor():
    adapter=AdapterGrace()
    stopped=set(); cap=None;last=None;previous_swap=None
    def restore():
        for p in list(stopped):
            if p.is_running():p.resume()
            stopped.discard(p)
    try:
        while True:
            battery=plistlib.loads(subprocess.check_output(['ioreg','-a','-r','-c','AppleSmartBattery']))[0]
            own=battery.get('ExternalConnected') and battery.get('AdapterDetails',{}).get('Name','').strip()=='70W USB-C Power Adapter'
            charge=int(battery['CurrentCapacity'])
            workers=[]
            for p in psutil.process_iter():
                try:
                    if sampling(p):workers.append(p)
                except (psutil.NoSuchProcess,psutil.AccessDenied):continue
            stopped.intersection_update(workers)
            active=[p for p in workers if p not in stopped and p.status()!=psutil.STATUS_STOPPED]
            power_stop=adapter.should_stop(own,charge,time.monotonic())
            if not own and not power_stop:
                log(charge=charge,active=len(active),paused=len(stopped),own_adapter=False)
                last=None
                time.sleep(3)
                continue
            if power_stop:
                for p in active:
                    try:
                        p.suspend()
                        stopped.add(p)
                    except psutil.NoSuchProcess:
                        pass
                log(charge=charge,active=0,paused=len(stopped),own_adapter=False)
                cap=None;last=None;time.sleep(3);continue
            raw=subprocess.check_output(['/usr/sbin/sysctl','kern.memorystatus_vm_pressure_level','vm.swapusage'],text=True)
            level=int(re.search(r'pressure_level:\s*(\d+)',raw)[1])
            swap=re.search(r'used\s*=\s*([\d.]+)([KMGT]?)',raw)
            used=float(swap[1])*1024**(' KMGT'.index(swap[2] or ' '))
            may_resume=level==1 and previous_swap is not None and used<=previous_swap
            previous_swap=used
            if cap is None and stopped and may_resume:
                restore()
                active=[p for p in workers if p.is_running() and p.status()!=psutil.STATUS_STOPPED]
            if last is not None and charge<last and active:cap=max(0,len(active)-1)
            if cap==0 and last is not None and charge>last:cap=1
            if not workers:cap=None
            if cap is not None:
                for p in sorted(active,key=lambda p:p.create_time(),reverse=True)[:max(0,len(active)-cap)]:
                    try:p.suspend();stopped.add(p);active.remove(p);log(action='shed',pid=p.pid,charge=charge,cap=cap)
                    except psutil.NoSuchProcess:pass
                for p in list(stopped)[:max(0,cap-len(active)) if may_resume else 0]:
                    if p.is_running():p.resume();active.append(p);log(action='resume',pid=p.pid,charge=charge)
                    stopped.discard(p)
            log(charge=charge,active=len(active),paused=len(stopped),cap=cap)
            last=charge;time.sleep(3)
    finally:restore()
if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:exit(0))
    with (HERE/'pilot-charge.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        monitor()
