"""Observe actual worker mappings across a full 15-minute power window without controlling jobs."""
import json,subprocess,sys,time
from pathlib import Path
from datetime import datetime,timezone,timedelta
p=Path(__file__).resolve().parent
target=datetime.fromisoformat(json.loads([x for x in (p/'parallel-pilot.jsonl').read_text().splitlines() if '"event": "increase limit"' in x][-1])['time'])+timedelta(minutes=15,seconds=15)
while True:
    subprocess.run([sys.executable,str(p/'live_worker_memory.py')],check=True)
    status=json.loads((p/'parallel-status.json').read_text())
    now=datetime.now(timezone.utc)
    print(now.isoformat(),status['battery'],status['pressure'],status['limit'],status['verified_15min_count'],flush=True)
    if now>=target or status['limit']<2:break
    time.sleep(min(55,(target-now).total_seconds()))
