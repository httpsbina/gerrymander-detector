"""Compare each enrolled reference with one verified poster tier."""
import csv, hashlib, json, sys
from pathlib import Path
import numpy as np

root = Path(__file__).resolve().parent
roll = root/'rollout-dec06'
state, tier = sys.argv[1:3]
assert state in ('CA','LA','UT','TN','OH','FL','TX','AL','NC') and tier in ('baseline','compactness','counties')
release = roll/'surcharge-selection'/('release-src' if state=='CA' else 'reference-release')
route = roll/'county-controls/production-routes'/f'{state}.json'
if route.exists() and state!='CA':
    release = roll/json.loads(route.read_text())['release']
early = state in ('AL','NC')
original = early and tier=='baseline'
if early:
    release = root if original else roll/'surcharge-selection/tier-release'
sys.path.insert(0, str(release))
import importlib.util
numeric = release/'compact_runtime.py' if early else roll/'population-release/compact_runtime.py'
spec = importlib.util.spec_from_file_location('pilot_numeric', numeric)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)

def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def compare(state, tier):
    bundle = roll/'county-controls/mmap-bundles'/state/'bundle'
    if early:
        bundle = roll/'state-capacity'/state/'bundle'
    meta = bundle/'manifest.json'
    proofs = {}
    release_hash=sha(release/'release.json')
    if early:
        match=bundle.parent/'matched.json'
        checked=json.loads(match.read_text())
        assert checked['bundle']==sha(meta) and checked['draws']>=2000
        assert checked['implementation']==sha(root/'compact_runtime.py')
        proofs['matched']=sha(match)
    if not original:
        proof=roll/'county-controls/mmap-bundles'/state/f'{tier}-verified.json'
        info=json.loads(proof.read_text())
        assert info['manifest']==sha(meta) and info['release_sha256']==release_hash
        assert info['numeric_sha256']==sha(roll/'population-release/compact_runtime.py')
        proofs[tier]=sha(proof)
    data = runtime.Compact(bundle)
    scores = {}
    for ref, labels in data.refs.items():
        values = data.score_full(labels)
        values['mean_polsby_popper'] = np.mean([data._shapes.compactness(labels,j) for j in range(data.k)])
        scores[ref] = {k:float(v) for k,v in values.items()}
    if state=='CA':
        assert set(scores)=={'cd119','cd120'}
    if '--check-refs' in sys.argv:
        print(state, list(scores),len(values))
        return
    keys = list(values)
    assert len(keys)==12
    rows, pins = [], {}
    for tier in (tier,):
        run = root/'pilot-runs'/('1.0.3' if original else '1.0.4')/state/tier
        path, = run.glob('audits/*/manifest.json')
        m = json.loads(path.read_text())
        assert (m['state'],m['tier'],m['status'],m['pass_count'])==(state,tier,'frozen',12)
        assert m['release_sha256']==release_hash
        assert m['inputs']==data.hashes and m['config']==data.cfg
        assert m.get('compact_manifest_sha256',sha(meta))==sha(meta)
        for name in (('protocol.py',) if original else ('protocol.py','compact_runtime.py')):
            assert sha(release/name)==m['code'][name]
        assert sha(path.with_name('diagnostics.csv'))==m['diagnostics_sha256']
        assert len(m['chain_heads'])==8
        steps, burn = m['steps'],m['protocol']['burn_in']
        sample = np.full((8,steps-burn,len(keys)),np.nan)
        for i,head in enumerate(m['chain_heads']):
            parent = None
            for end in range(100,steps+1,100):
                p = run/f'chain-{i}'/f'{end:08d}'/'receipt.json'
                r = json.loads(p.read_text())
                assert r['end']==end and r['identity']['chain']==i
                assert r['parent']==parent
                parent = sha(p)
                trace = p.with_name('trace.csv')
                assert sha(trace)==r['files']['trace.csv']
                with trace.open() as f:
                    segment = list(csv.DictReader(f))
                assert [int(x['step']) for x in segment]==list(range(end-99,end+1))
                for x in segment:
                    j=int(x['step'])-burn-1
                    if j>=0:
                        sample[i,j]=[float(x[k]) for k in keys]
            assert parent==head
        assert np.isfinite(sample).all()
        for ref, values in scores.items():
            for j,k in enumerate(keys):
                x, a = values[k], sample[:,:,j]
                below, tied = int((a<x).sum()), int((a==x).sum())
                rows.append(dict(state=state,plan=ref,tier=tier,steps=steps,metric=k,enacted=x,
                    n=a.size,median=float(np.median(a)),below=below,tied=tied,above=a.size-below-tied,
                    percent_at_or_below=100*(below+tied)/a.size))
        pins[str(path.relative_to(root))]=sha(path)
    out = root/'enacted-results'
    out.mkdir(exist_ok=True)
    result = out/f'{state}-{tier}-results.csv'
    temp = result.with_suffix('.tmp')
    with temp.open('w') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(result)
    receipt=out/f'{state}-{tier}-provenance.json'
    temp=receipt.with_suffix('.tmp')
    temp.write_text(json.dumps(dict(manifests=pins,
        bundle_sha256=sha(meta),production_proofs=proofs,numeric_sha256=sha(numeric),script_sha256=sha(Path(__file__)),results_sha256=sha(result),
        as_drawn_pp=dict(zip(data.refs,data.reference_pp)),unit_scores=scores),indent=2)+'\n')

    temp.replace(receipt)

if __name__=='__main__':
    compare(state,tier)
