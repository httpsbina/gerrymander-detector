"""Screen new disconnected state graphs against the federal terminal and route inventory."""
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from zoneinfo import ZoneInfo
from overnight_ferries import screen

R=Path(__file__).resolve().parent
sys.path.insert(0,str(R.parent))
from mac_sweep import host_sample
from surcharge_selection import powered

end=datetime(2026,12,8,8,30,tzinfo=ZoneInfo('America/New_York'))

def run():
    attempts={}
    while datetime.now(end.tzinfo)<end:
        pending=[]
        for f in sorted(R.glob('??/overnight-geography/report.json')):
            folder=f.parent
            if (folder/'ferry-screen.json').exists():continue
            components=json.loads((folder/'components.json').read_text())
            if len(components)>1 and attempts.get(folder,0)<3:pending.append(folder)
        if not pending:time.sleep(45);continue
        level,a=host_sample();time.sleep(2);level2,b=host_sample()
        if level!=1 or level2!=1 or b>a or not powered():time.sleep(30);continue
        folder=pending[0]
        try:
            out=screen(folder.parent.name)
            print(datetime.now(end.tzinfo),folder.parent.name,len(out['components']),out['components_with_ferries'],flush=True)
        except Exception as exc:
            attempts[folder]=attempts.get(folder,0)+1
            print(folder.parent.name,type(exc).__name__,str(exc),flush=True)
        time.sleep(1)
if __name__=='__main__':
    with (R/'overnight-ferry-queue.lock').open('a') as file:
        fcntl.flock(file,fcntl.LOCK_EX|fcntl.LOCK_NB)
        run()
