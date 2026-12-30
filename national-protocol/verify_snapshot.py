from pathlib import Path
from hashlib import sha256
import csv,json
d=Path(__file__).resolve().parent
def digest(p):return sha256(p.read_bytes()).hexdigest()
def check():
    audits=list((d/'pilot-runs').glob('*/*/*/audits/*/decision.json'))
    results=list((d/'enacted-results').glob('*-provenance.json'))
    assert audits and results
    for f in audits:
        dec=json.loads(f.read_text())
        assert digest(f.with_name('diagnostics.csv'))==dec['diagnostics_sha256'],f
        assert len(dec['chain_heads'])==8
        assert dec['steps']==int(f.parent.name)
        if dec['status']=='frozen':
            assert f.with_name('manifest.json').is_file(),f
    for f in results:
        proof=json.loads(f.read_text())
        assert digest(f.with_name(f.name.replace('-provenance.json','-results.csv')))==proof['results_sha256'],f
        for rel,h in proof['manifests'].items():
            assert digest(d/rel)==h,rel
    with (d/'status.csv').open() as stream:
        rows=list(csv.DictReader(stream))
    assert len({(r['state'],r['tier']) for r in rows})==len(rows)==132
    print(len(audits),'audit hashes,',len(results),'result tables and their manifest hashes,',len(rows),'state/tier rows verified')
if __name__=='__main__':
    check()
