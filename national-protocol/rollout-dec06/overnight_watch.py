"""Record shift health and incoming controls with local timestamps until the 09:00 handoff."""
import csv
from datetime import datetime
import fcntl
import json
from pathlib import Path
import shutil
import subprocess
import time
import sys
from zoneinfo import ZoneInfo

from overnight_status import update, ROOT, N

ET = ZoneInfo('America/New_York')
END = datetime(2026,12,8,9,tzinfo=ET)
DEST = ROOT/'overnight-watch.jsonl'


def record():
    ts=datetime.now(ET)
    supervisor=(ROOT/'surcharge-selection/controller.pid').read_text().strip()
    rows=subprocess.run(['/bin/ps','-Ao','pid=,ppid=,etime=,pcpu=,command='],capture_output=True,text=True,check=True).stdout.splitlines()
    active=[]
    for row in rows:
        cols=row.strip().split(None,4)
        if len(cols)!=5:continue
        cmd=cols[-1]
        scripts=('run_surcharge_queue.py','surcharge_selection.py','surcharge_live.py','overnight_geography.py')
        if any(name in cmd.split() or any(arg.endswith('/'+name) for arg in cmd.split()) for name in scripts):
            # Record only public simulation scripts and numeric process information.
            active.append(dict(pid=int(cols[0]),parent=int(cols[1]),elapsed=cols[2],cpu=cols[3],script=next(n for n in scripts if n in cmd)))
    import plistlib
    power=plistlib.loads(subprocess.check_output(['/usr/sbin/ioreg','-a','-r','-c','AppleSmartBattery']))[0]['ExternalConnected']
    vm=subprocess.check_output(['/usr/sbin/sysctl','kern.memorystatus_vm_pressure_level','vm.swapusage'],text=True).strip()
    intake={}
    for state in ('TX','PA'):
        intake[state]={p.name:[p.stat().st_size,p.stat().st_mtime_ns] for p in (N/'pilot-inputs'/state).iterdir() if p.is_file()}
    trials={}
    for s,w in [(s,str(w)) for w in (0.5,0.75,1.0,1.5) for s in ('NC','AL','TX','PA') if (ROOT/'surcharge-selection'/s/str(w)).is_dir()]:
        base=ROOT/'surcharge-selection'/s/w
        trials[s+'/'+w]=len(list(base.glob('chain-*/occupancy.json')))
    obj=dict(time=ts.isoformat(),external_power=power,memory=vm,disk_free=shutil.disk_usage(ROOT).free,supervisor=supervisor,processes=active,intake=intake,trials=trials)
    with DEST.open('a') as f:f.write(json.dumps(obj)+'\n')
    subprocess.run([sys.executable,str(ROOT/'overnight_receipts.py')],check=True)
    return power


if __name__=='__main__':
    with (ROOT/'overnight-watch.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while datetime.now(ET)<END:
            try:
                powered=record()
            except Exception as exc:
                print(datetime.now(ET),type(exc).__name__,str(exc),flush=True)
                powered=False
            delay=min(600 if not powered else 900,(END-datetime.now(ET)).total_seconds())
            if delay>0:time.sleep(delay)
