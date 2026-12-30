"""Resume queued RI and NC production after the last engineering measurement."""
import os
from pathlib import Path
import subprocess
import sys
import time

out=Path(__file__).resolve().parent
root=out.parents[1]
sys.path.insert(0,str(root))
tx=out/'TX-engineering'
while not (tx/'compact/selection.json').is_file():
    if (tx/'recovery.log').is_file() and 'Traceback (most recent call last)' in (tx/'recovery.log').read_text():break
    time.sleep(10)
from campaign import history,decide
from protocol import P
from run_pilot import note
states=['RI','NC']
while states:
    pending=[]
    for state in states:
        live=[]
        for tier in P['tiers']:
            if (out/state/'holds'/f'{tier}.json').is_file():continue
            h=history(root/'pilot-runs'/P['version']/state/tier)
            if not h or decide(h)[0] not in ('stalled','frozen','did not converge'):live.append(tier)
        if live:
            with (out/state/'dispatch.log').open('a') as f:
                result=subprocess.run([sys.executable,'-Bu',str(root/'compact_dispatch.py'),'wave',state],
                                      stdout=f,stderr=subprocess.STDOUT)
            if result.returncode:note(f'{state} production wave exited {result.returncode}. See dispatch.log and per-chain logs.')
            else:pending.append(state)
    states=pending
