"""Run a single analysis between worker launches, with a sampled RSS limit."""
import argparse
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import json
from pressure_inventory import record

HERE = Path(__file__).resolve().parent
SLOT = HERE / 'analysis-slot.lock'


def acquire():
    stream = SLOT.open('a')
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        stream.close()
        return None
    return stream


def pressure():
    return int(subprocess.check_output(['sysctl', '-n', 'kern.memorystatus_vm_pressure_level']))


def run(command, cap_mib):
    slot = acquire()
    if slot is None:
        raise SystemExit('Analysis or worker startup already occupies this slot.')
    with slot:
        initial = pressure()
        if initial not in (1, 2):
            raise SystemExit('Critical pressure: analysis deferred.')
        child = subprocess.Popen(command, start_new_session=True)
        try:
            while child.poll() is None:
                table = subprocess.check_output(['ps','-axo','pgid=,rss='], text=True)
                total = sum(int(rss)*1024 for pgid,rss in (row.split() for row in table.splitlines()) if int(pgid)==child.pid)
                level = pressure()
                if total > cap_mib * 1024**2 or level > initial:
                    if initial == 1 and level == 2:
                        record(HERE, 'analysis')
                        with (HERE/'analysis-pressure.jsonl').open('a') as log:
                            print(json.dumps(dict(time=time.time(), pid=child.pid, rss_bytes=total)), file=log)
                    print(f'Analysis stopped: RSS={total}, pressure={level}', flush=True)
                    return 75
                initial = min(level, initial)
                time.sleep(.25)
            return child.returncode
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cap-mib', type=int, required=True)
    parser.add_argument('command', nargs='+')
    args = parser.parse_args()
    sys.exit(run(args.command, args.cap_mib))
