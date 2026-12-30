"""Follow the active staged build with the remaining report-mode state units."""
from datetime import datetime
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

R=Path(__file__).resolve().parent
end=datetime(2026,12,8,8,30,tzinfo=ZoneInfo('America/New_York'))

def building():
    result=subprocess.run(['/usr/sbin/lsof','-t',str(R/'overnight-geography.log')],stdout=subprocess.PIPE,text=True)
    return bool(result.stdout.strip())

if __name__=='__main__':
    with (R/'overnight-geo-followup.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while building():
            if datetime.now(end.tzinfo)>=end:sys.exit()
            time.sleep(30)
        if datetime.now(end.tzinfo)<end:
            os.execv(sys.executable,[sys.executable,'-Bu',str(R/'overnight_geography.py'),'--coverage'])
