"""Append host RSS snapshots without collecting private command-line arguments."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess


def record(folder, observer):
    output = subprocess.check_output(['ps','-axo','pid=,ppid=,rss=,comm='], text=True)
    rows = []
    for line in output.splitlines():
        pid, parent, rss, name = line.split(None, 3)
        rows.append(dict(pid=int(pid), parent=int(parent), rss_KiB=int(rss), name=Path(name).name))
    largest = sorted(rows, key=lambda r: r['rss_KiB'], reverse=True)[:10]
    swap = subprocess.check_output(['sysctl','-n','vm.swapusage'], text=True).strip()
    with (folder/'pressure-inventories.jsonl').open('a') as out:
        print(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(), observer=observer,
                              pressure=2, swap=swap, processes=largest)), file=out)
