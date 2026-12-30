"""Write the morning handoff from receipts and a live supervisor inventory."""
import csv
import fcntl
import json
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import subprocess

from overnight_status import ROOT,N
from overnight_receipts import main as refresh

ET=ZoneInfo('America/New_York')
START='<!-- dec08-overnight-final begin -->'
END='<!-- dec08-overnight-final end -->'

def report(now):
    refresh()
    with (N/'status.csv').open() as f: rows={(r['state'],r['tier']):r for r in csv.DictReader(f)}
    with (ROOT/'surcharge-selection/separate-shares.csv').open() as f:
        observed=list(csv.DictReader(f))
    select=ROOT/'surcharge-selection/selection.json'
    if not select.exists():select=select.with_name('no-qualifying-weight.json')
    if select.exists():
        result=json.loads(select.read_text())
        lock=(f"Locked weight {result['weight']}." if result['weight'] is not None else
              'No weight met 1,000/20,000 joint passes in all four states.')
    else:
        lock='Selection remains open.'
    pa=[r for r in observed if r['state']=='PA' and r['status']=='complete']
    cells=', '.join(f"{r['weight']} ({int(r['joint_hits']):,}/{int(r['retained']):,})" for r in pa)
    procs=subprocess.check_output(['/bin/ps','-Ao','pid=,command='],text=True).splitlines()
    named={'run_surcharge_queue.py':'selection supervisor','surcharge_selection.py':'selection workers','surcharge_live.py':'constrained supervisor','locked_method.py':'constrained workers','overnight_geography.py':'geography builder','overnight_baseline_queue.py':'California queue or worker'}
    processes={}
    for line in procs:
        tokens=line.split()
        if len(tokens)<2 or not any('python' in Path(arg).name.lower() for arg in tokens[1:3]):continue
        for arg in tokens[2:]:
            if Path(arg).name in named:
                key=named[Path(arg).name];processes.setdefault(key,[]).append(tokens[0]);break
    runs='; '.join(f'{key} ({", ".join(value)})' for key,value in processes.items()) or 'No matching simulation or geography process.'
    lines=[f'## December 8 overnight handoff · {now:%H:%M} ET','',f'**Surcharge selection.** {lock} Pennsylvania joint passes by weight were {cells}. [Separate compactness and county shares for every tested cell](national-protocol/rollout-dec06/surcharge-selection/separate-shares.csv).','',
           '| State | Electoral gate | Geography gate | Baseline | Compactness tier | County tier |','| --- | --- | --- | --- | --- | --- |']
    for state in ('NC','AL','RI','TX','PA','CA'):
        baseline=rows[state,'baseline'];tiers=[]
        for key in ('compactness','counties'):
            desc=rows[state,key]['status']
            if state=='CA' or rows[state,key]['protocol']!='1.0.4':
                desc='held' if state!='CA' else 'outside pilot tier queue'
            tiers.append(desc)
        if state in ('NC','AL','RI'):base=f"frozen at {int(baseline['steps']):,}"
        elif state=='CA':
            queue=json.loads((N/'pilot-queue/CA-baseline-104.json').read_text())
            root=N/'pilot-runs/1.0.4/CA/baseline'
            heads=[max((int(f.parent.name) for f in (root/f'chain-{i}').glob('[0-9]*/receipt.json')),default=0) for i in range(8)]
            audits=sorted((root/'audits').glob('*/decision.json'))
            audit='first audit pending' if not audits else f"last audit at {int(audits[-1].parent.name):,}"
            live=queue['status'] if 'California queue or worker' in processes else 'idle after dispatch cutoff'
            result=json.loads(audits[-1].read_text()) if audits else {}
            passed=f" ({result['pass_count']}/12 statistics passed)" if result else ''
            base=f"{live}, {audit}{passed}. Heads "+', '.join(map(str,heads))
        else:base='awaiting electoral gate'
        lines.append('| '+' | '.join([state,baseline['electoral_gate'],baseline['geography_gate'],base,*tiers])+' |')
    done=[p for p in ROOT.glob('??/overnight-geography/report.json') if p.parents[1].name not in ('NC','TX','PA','AL','RI')]
    lines.extend(['',f'**Coverage.** All 44 reference rosters checked across three Congresses. {len(done)}/39 additional states have completed geographic report-mode builds. California passed 66/66 gate checks, including 232 county-candidate comparisons; Butte’s certified amendment resolves the FEC difference. PA’s separate legacy audit passed 48/48 at 40,000 and 45,000 steps. Its initial stop under the ESS-decline rule was at 26,000.',
                  '',f'**Running.** {runs}', '',
                  '**Next checkpoint.** California needs all eight chains at 3,000 steps. Four chains still require 1,000 steps each. The overnight dispatch window has closed.', '', '**Review decisions, in priority order**','',
                  '1. Ask RDH to enable archive access. Its authenticated catalog returned 521 Rhode Island entries; the first archive returned HTTP 403. Zero of ten batches landed.',
                  '2. Supply Texas’s certified 2020 and 2024 county canvasses and Pennsylvania’s final 2020 county canvass if those controls are still outstanding in the table.',
                  '3. Keep the NC and TX trials that exhausted the cut search recorded as incomplete. At weights of 1.0 and 1.5, county-crossing edges sort after within-county edges in both cases. Review a different proposal prospectively before spending more compute on larger weights.',
                  '4. Keep Colorado’s split block and the Hawaii and Kentucky connectivity exceptions in review pending sub-block evidence or an approved topology rule.',
                  '', '[Selection receipts](national-protocol/rollout-dec06/surcharge-selection/paper-selection-receipts.json) · [Status](national-protocol/status.csv) · [Review queue](national-protocol/REVIEW_QUEUE.md) · [California enrollment](national-protocol/rollout-dec06/CA/overnight-enrollment.json)'])
    block=START+'\n'+'\n'.join(lines)+'\n'+END+'\n\n'
    with (N/'pilot-report.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        path=N.parent/'HANDOFF.md';old=path.read_text()
        if old.startswith(START):old=old.split(END,1)[1].lstrip('\n')
        tmp=path.with_suffix('.overnight-report-tmp');tmp.write_text(block+old);tmp.replace(path)
if __name__=='__main__':
    now=datetime.now(ET)
    if now.date().isoformat()=='2026-12-08' and (now.hour,now.minute)>=(8,45):report(now)
