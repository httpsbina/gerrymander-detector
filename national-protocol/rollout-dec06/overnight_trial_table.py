"""Publish complete selection cells only, preserving numerator and denominator."""
import csv
import hashlib
import json
import fcntl
import os
from tempfile import NamedTemporaryFile
from pathlib import Path

from overnight_receipts import replace_section
from overnight_status import ROOT, N


def main():
    table=[];manifest=[]
    control=ROOT/'county-surcharge-104/baseline-first-3000.csv'
    with control.open() as f:
        controls=list(csv.DictReader(f))
    for state in ('NC','AL'):
        rows=[r for r in controls if r['state']==state]
        assert sorted(int(r['chain']) for r in rows)==list(range(8))
        assert all(int(r['retained'])==2500 and float(r['weight'])==0 for r in rows)
        table.append((state,0,20000,*(sum(int(r[k]) for r in rows) for k in ('compact','county','both')),'baseline'))
    manifest.append({'file':str(control.relative_to(N)), 'sha256':hashlib.sha256(control.read_bytes()).hexdigest()})
    for weight in (0.25,0.5,0.75,1.0,1.5):
        for state in ('NC','AL','TX','PA'):
            earlier=state in ('NC','AL') and weight in (0.25,0.75)
            base=ROOT/('county-surcharge-104' if earlier else 'surcharge-selection')/state/str(weight)
            files=[base/f'chain-{i}'/('shares.json' if earlier else 'occupancy.json') for i in range(8)]
            if not all(f.exists() for f in files):continue
            sums=[0,0,0]
            for i,p in enumerate(files):
                raw=p.read_bytes(); r=json.loads(raw)
                assert (r['state'],r['weight'],r['chain'],r['retained'])==(state,weight,i,2500)
                counts=[r['compact'],r['county'],r['both']] if earlier else [r['hits'][key] for key in ('compactness','counties','both')]
                assert 0<=counts[2]<=min(counts[:2]) and max(counts)<=2500
                sums=[a+b for a,b in zip(sums,counts)]
                manifest.append({'file':str(p.relative_to(N)), 'sha256':hashlib.sha256(raw).hexdigest()})
            table.append((state,weight,20000,*sums,"complete"))
    for partial in (ROOT/'surcharge-selection').glob('*/*/partial-shares.json'):
        raw=partial.read_bytes()
        result=json.loads(raw)
        if result['complete_rescore']:
            rows=result['chains']
            assert sorted(row['chain'] for row in rows)==list(range(8))
            total=sum(row['retained'] for row in rows)
            hits=[sum(row['hits'][key] for row in rows) for key in ('compactness','counties','both')]
            state,weight=result['state'],result['weight']
            assert partial.parent.name==str(weight) and partial.parent.parent.name==state
            for row in rows:
                head=partial.parent/f"chain-{row['chain']}"/f"{row['end']:08d}"/'receipt.json'
                assert hashlib.sha256(head.read_bytes()).hexdigest()==row['head']
            table.append((state,weight,total,*hits,'stopped'))
            manifest.append({'file':str(partial.relative_to(N)), 'sha256':hashlib.sha256(raw).hexdigest()})
    for hold in (ROOT/'surcharge-selection').glob('hold-*.json'):
        raw=hold.read_bytes()
        rec=json.loads(raw)
        state,weight=rec['state'],rec['weight']
        cell=hold.parent/state/str(weight)
        if cell.is_dir() and not any(cell.glob('chain-*/*/receipt.json')):
            table.append((state,weight,0,0,0,0,'no checkpoint'))
            manifest.append({'file':str(hold.relative_to(N)),'sha256':hashlib.sha256(raw).hexdigest()})
    table.sort(key=lambda row:(row[1],row[0]))
    path=ROOT/'surcharge-selection/separate-shares.csv'
    with NamedTemporaryFile('w',dir=path.parent,delete=False,newline='') as stage:
        writer=csv.writer(stage)
        writer.writerow(('state','weight','retained','compact_hits','county_hits','joint_hits','status','compact_share','county_share','joint_share'))
        for row in table:
            writer.writerow((*row,*(k/row[2] if row[2] else '' for k in row[3:6])))
    os.replace(stage.name,path)
    receipt=ROOT/'surcharge-selection'/ 'paper-selection-receipts.json'
    with NamedTemporaryFile('w',dir=receipt.parent,delete=False) as stage:
        json.dump(manifest,stage,indent=2)
        stage.write('\n')
    os.replace(stage.name,receipt)
    header='### Prospective county-surcharge selection'
    body=[header,'','| State | Weight | Retained draws | Meet compactness floor | Meet split-county cap | Meet both |',
          '| --- | ---: | ---: | ---: | ---: | ---: |']
    for state,weight,total,*rest in table:
        a,b,c,status=rest
        if total==0:
            body.append(f'| {state} | {weight:g} | 0 (no checkpoint) | N/A | N/A | N/A |')
            continue
        cells=' | '.join(f'{k:,} ({k/total:.3%})' for k in (a,b,c))
        label=f'{total:,}' if status!='stopped' else f'{total:,} (stopped)'
        body.append(f'| {state} | {weight:g} | {label} | {cells} |')
    body.extend(['','Each completed cell contains eight chains with 2,500 retained draws apiece. Stopped cells use only committed post-burn-in draws and contribute descriptive shares only. Selection requires 1,000 joint passes in every selection state. [Chain receipts](../national-protocol/rollout-dec06/surcharge-selection/paper-selection-receipts.json)'])
    decision=ROOT/'surcharge-selection/no-qualifying-weight.json'
    if decision.exists():
        from overnight_selection_evidence import elimination_evidence
        checked=elimination_evidence(ROOT)
        if checked is None or checked!=json.loads(decision.read_text()):
            raise ValueError('Selection decision differs from terminal receipts')
        body.extend(['', 'Every candidate weight had at least one completed state below 1,000 joint passes in 20,000 draws. No common weight qualified. [Decision and receipt hashes](../national-protocol/rollout-dec06/surcharge-selection/no-qualifying-weight.json)'])
    paper=N.parent/'redraw-comparison-20261124/PAPER_RESULTS_DRAFT.md'
    with (N/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if '<!-- overnight-surcharge begin -->' not in paper.read_text():
            s=paper.read_text()
            start=s.index(header);end=s.index('[Chain receipts](../national-protocol/rollout-dec06/surcharge-selection)',start)+len('[Chain receipts](../national-protocol/rollout-dec06/surcharge-selection)')
            paper.write_text(s[:start]+'<!-- overnight-surcharge begin -->\n<!-- overnight-surcharge end -->'+s[end:])
        replace_section(paper,'overnight-surcharge','\n'.join(body))
if __name__=='__main__':main()
