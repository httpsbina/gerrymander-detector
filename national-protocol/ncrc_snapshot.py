"""Pin the latest committed decisions for the poster without altering production."""
import fcntl
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
CUTOFF = datetime(2027, 1, 3, 9, tzinfo=ZoneInfo('America/New_York'))
STATES = 'AL NC CA TX LA FL OH TN UT'.split()

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def snapshot(at):
    def eligible(path):
        return path.is_file() and max(path.stat().st_mtime, path.parent.stat().st_mtime) <= at.timestamp()
    rows=[]
    for st in STATES:
        for tier in ('baseline','compactness','counties'):
            version='1.0.3' if st in ('AL','NC') and tier=='baseline' else '1.0.4'
            base=ROOT/'pilot-runs'/version/st/tier
            row=dict(state=st,tier=tier,status='no completed audit',receipts={})
            rows.append(row)
            def pin(p):
                row['receipts'][str(p.relative_to(ROOT))]=sha(p)
            if tier!='baseline' and (st in ('CA','FL','OH')):
                row['status']='outside poster queue'
            trial=ROOT/'rollout-dec06/state-feasibility'/st/'result.json'
            if tier!='baseline' and eligible(trial):
                pin(trial)
                row['trial']=json.loads(trial.read_text())['tiers'][tier]
                if row['trial']['status']=='infeasible':
                    row['status']='infeasible'
            audits=sorted(p for p in base.glob('audits/*/decision.json') if eligible(p))
            if not audits:continue
            path=audits[-1]
            d=json.loads(path.read_text())
            assert (d['state'],d['tier'],d['steps'])==(st,tier,int(path.parent.name))
            diag=path.with_name('diagnostics.csv')
            assert sha(diag)==d['diagnostics_sha256']
            pin(path);pin(diag)
            row.update(status=d['status'],steps=d['steps'],passing=d['pass_count'])
            if d['status']=='frozen':
                manifest=path.with_name('manifest.json')
                m=json.loads(manifest.read_text())
                assert eligible(manifest) and m['diagnostics_sha256']==sha(diag)
                assert m['chain_heads']==d['chain_heads'] and len(d['chain_heads'])==8
                assert d['pass_count']==12 and json.loads(audits[-2].read_text())['pass_count']==12
                assert sha(audits[-2])==m['confirming_previous_audit_sha256']
                pin(manifest);pin(audits[-2])
                for i,h in enumerate(d['chain_heads']):
                    assert sha(base/f'chain-{i}'/path.parent.name/'receipt.json')==h
    return dict(as_of=at.isoformat(),tiers=rows)

if __name__=='__main__':
    with (ROOT/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        now=datetime.now(timezone.utc)
        dest=ROOT/'ncrc-2027'/'jan03-snapshot.json'
        if dest.exists():
            data=json.loads(dest.read_text())
            for r in data['tiers']:
                for p,h in r['receipts'].items():assert sha(ROOT/p)==h
        else:
            data=snapshot(min(now,CUTOFF))
            if now>=CUTOFF:
                dest.parent.mkdir(exist_ok=True)
                tmp=dest.with_suffix('.tmp')
                tmp.write_text(json.dumps(data,indent=2)+'\n')
                os.replace(tmp,dest)
            else:print('Preview only. No poster freeze before January 3.')
        for r in data['tiers']:print(r['state'],r['tier'],r['status'],r.get('steps',''))
