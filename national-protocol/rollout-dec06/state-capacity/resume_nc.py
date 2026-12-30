"""Resume unaffected NC tiers when the isolated capacity measurements finish."""
from pathlib import Path
import subprocess
import sys
import time

out=Path(__file__).resolve().parent
root=out.parents[1]
while not (out/'dispatch-order.json').is_file():time.sleep(10)
sys.path.insert(0,str(root))
from campaign import history,decide
from protocol import P
while True:
    pending=[]
    for tier in P['tiers']:
        if (out/'NC/holds'/f'{tier}.json').exists():continue
        h=history(root/'pilot-runs'/P['version']/'NC'/tier)
        if not h or decide(h)[0] not in ('stalled','frozen','did not converge'):pending.append(tier)
    if not pending:break
    subprocess.run([sys.executable,'-Bu',str(root/'compact_dispatch.py'),'wave','NC'],check=True)
