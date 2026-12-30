"""Record current process RSS and the distinct mapped inputs for each PEAK sampling worker."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess

here = Path(__file__).resolve().parent
def output(*args):
    return subprocess.check_output(args, text=True)
rows = []
for line in output('ps','-axo','pid=,ppid=,rss=,command=').splitlines():
    columns = line.split(None,3)
    if len(columns) != 4:
        continue
    pid, parent, rss, command = columns
    args = command.split()
    if not args or 'python' not in Path(args[0]).name.lower() or 'stage' not in args or 'national-protocol/' not in command:
        continue
    paths = [s[1:] for s in output('/usr/sbin/lsof','-p',pid,'-Fn').splitlines() if s.startswith('n/')]
    maps = sorted({x for x in paths if x.endswith('.npy')})
    raw = sorted({x for x in paths if x.endswith(('.gpkg','block_votes.csv.gz','resident_blocks.csv.gz'))})
    rows.append(dict(pid=int(pid),ppid=int(parent),rss_KiB=int(rss),stage=args[args.index('stage')+1:][:3],
                     mapped_files=maps,raw_files=raw))
record = dict(time=datetime.now(timezone.utc).isoformat(),memory=output('sysctl','kern.memorystatus_vm_pressure_level','vm.swapusage').splitlines(),workers=rows)
with (here/'live-memory.jsonl').open('a') as out:
    print(json.dumps(record),file=out)
for row in rows:
    print(row['pid'],row['stage'],row['rss_KiB'],len(row['mapped_files']),row['raw_files'])
