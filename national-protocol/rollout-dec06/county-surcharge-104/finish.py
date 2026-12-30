"""Publish the guarded sensitivity summary after the official 51,800 audit."""
import csv
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

OUT=Path(__file__).resolve().parent
N=OUT.parents[1]
audit=N/'pilot-runs/1.0.3/NC/baseline/audits/00051800'
while not (OUT/'shares.csv').exists() or not (audit/'decision.json').exists():
    time.sleep(30)
subprocess.run([sys.executable,'-B',str(N/'summarize_county_surcharge.py')],check=True)
decision=json.loads((audit/'decision.json').read_text())
assert hashlib.sha256((audit/'diagnostics.csv').read_bytes()).hexdigest()==decision['diagnostics_sha256']
rows=list(csv.DictReader((audit/'diagnostics.csv').open()))
summary=list(csv.DictReader((OUT/'summary.csv').open()))
assert len(rows)==12 and len(decision['chain_heads'])==8 and len(summary)==6
assert all(int(r['retained'])==20000 and int(r['chains'])==8 for r in summary)
drops=[r['metric'] for r in rows if r['ess_decline']=='True']
title='### December 7 county-surcharge results and NC confirmation'
lines=[title,'',f"NC at 51,800 per chain: {decision['status']}, {decision['pass_count']}/12 statistics. "
       f"ESS declines against 34,500: {', '.join(drops) or 'none'}. "
       f"[Diagnostics](national-protocol/pilot-runs/1.0.3/NC/baseline/audits/00051800/diagnostics.csv).",'',
       'All cells use 20,000 post-burn-in draws, eight chains, and the same 3,000-step window. Weight zero uses production baseline draws.',
       '', '| State | County surcharge | Compactness passes | Split-county passes | Both |','|---|---:|---:|---:|---:|']
for row in summary:
    lines.append('| '+' | '.join([row['state'],row['weight']]+
          [f"{row[k+'_hits']} ({float(row[k+'_pct']):.3f}%)" for k in ['compact','county','both']])+' |')
lines+=['','[Verified chain counts and heads](national-protocol/rollout-dec06/county-surcharge-104/verified-per-chain.csv) · '
        '[Chain ranges](national-protocol/rollout-dec06/county-surcharge-104/summary.csv). '
        'The percentages describe short correlated chains from different proposal distributions. Both production tiers remain held. '
        'RI and AL supplements paused at 6,000 and 13,200 per chain. Their production freezes are 3,000 and 10,200.',
        '', 'PA legacy: 48/48 at both 40,000 and 45,000. Rescoring 3,560 archived assignments reproduced the full Carter rank counts and paired diagnostics. '
        '[PA comparison with half-chain checks](national-protocol/rollout-dec06/PA/legacy-45000-comparison.csv). '
        '[Draft checks](national-protocol/rollout-dec06/dec07-paper-check.md) · [RDH requested files](national-protocol/rollout-dec06/rdh-file-list.csv).',
        '', 'TODO: review the surcharge sensitivity before choosing constrained-tier definitions. Ingest certified county controls for TX and PA. Review the CA 2024 block-vote source.']
with (N/'pilot-report.lock').open('a') as lock:
    fcntl.flock(lock,fcntl.LOCK_EX)
    handoff=N.parent/'HANDOFF.md'
    if title not in handoff.read_text():
        with handoff.open('a') as f:
            f.write('\n'+'\n'.join(lines)+'\n')
print('\n'.join(lines))
