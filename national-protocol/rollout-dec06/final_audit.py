from acquire import ROOT
from pathlib import Path
import csv,json,hashlib
N=ROOT.parent
states={p.stem for p in (N/'states').glob('*.json')}
pilots={'AL','NC','PA','RI','TX'}
others=states-pilots
inventory=list(csv.DictReader((ROOT/'source-inventory.csv').open()))
assert all(r['retrieved'] and r['url'] and len(r['sha256'])==64 for r in inventory)
rows=list(csv.DictReader((N/'status.csv').open()))
assert len(states)==44 and len(rows)==132 and len(set((r['state'],r['tier']) for r in rows))==132
report={}
for state in sorted(states):
    p=ROOT/state
    c=json.loads((p/'cd119-coverage.json').read_text())
    assert c['missing']==c['extra']==0
    a=json.loads((p/'baf-screen.json').read_text())
    assert a['blocks']==c['blocks'] and a['population']>0
    receipt=json.loads((p/'gate.json').read_text())
    status=next(r for r in rows if r['state']==state)
    assert set(json.loads(status['gate_failures']))=={k for k,v in receipt.items() if v['status']!='pass'}
    if state in others:
        assert all((p/f).exists() for f in ['fec.json','vest2020.zip.receipt.json','rdh-block-2020.json'])
        assert (p/'rdh-block-2024.json').exists() or state=='CA'
        assert len(list(p.glob('tl_*_tabblock20.zip.receipt.json')))==1
    else:
        cli=json.loads((p/'enrollment-103.json').read_text())
        assert cli['checks']['runtime']['status']=='pass'
        if any(v['status']!='pass' for v in receipt.values()):
            assert cli['enrollment']==status['enrollment']=='blocked'
        else:
            assert status['enrollment']=='enrolled'
            ledger=N/'pilot-runs'/status['protocol']/state/'enrollment'/cli['identity']['inputs']['controls.json']/cli['adjustments']['file']
            assert hashlib.sha256(ledger.read_bytes()).hexdigest()==cli['adjustments']['sha256']
        assert all(cli['checks'][k]==v for k,v in receipt.items())
        report[state]={k:100*v['maximum'] for k,v in receipt.items() if k.startswith('reference_deviation/')}
print('Verified 132 state-tier rows; 44 population and reference snapshot coverages; five runtime enrollment receipts.')
print(json.dumps(report,indent=2))
print('Source inventory entries',len(inventory))
