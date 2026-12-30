"""Compare each enrolled reference with all three confirmed mmap tiers."""
import csv, hashlib, json, sys
from pathlib import Path
import numpy as np

root = Path(__file__).resolve().parent
roll = root/'rollout-dec06'
release = roll/'surcharge-selection/reference-release'
sys.path.insert(0, str(release))
import importlib.util
numeric = roll/'population-release/compact_runtime.py'
spec = importlib.util.spec_from_file_location('pilot_numeric', numeric)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)

def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def compare(state):
    bundle = roll/'county-controls/mmap-bundles'/state/'bundle'
    meta = bundle/'manifest.json'
    proofs = {}
    for tier in ('baseline','compactness','counties'):
        proof = bundle.parent/f'{tier}-verified.json'
        info = json.loads(proof.read_text())
        assert info['manifest']==sha(meta) and info['numeric_sha256']==sha(numeric)
        assert info['release_sha256']==sha(release/'release.json')
        proofs[tier]=sha(proof)
    data = runtime.Compact(bundle)
    scores = {}
    for ref, labels in data.refs.items():
        values = data.score_full(labels)
        values['mean_polsby_popper'] = np.mean([data._shapes.compactness(labels,j) for j in range(data.k)])
        scores[ref] = {k:float(v) for k,v in values.items()}
    keys = list(values)
    assert len(keys)==12
    rows, pins = [], {}
    for tier in ('baseline','compactness','counties'):
        run = root/'pilot-runs/1.0.4'/state/tier
        path, = run.glob('audits/*/manifest.json')
        m = json.loads(path.read_text())
        assert (m['state'],m['tier'],m['status'],m['pass_count'])==(state,tier,'frozen',12)
        assert m['inputs']==data.hashes and m['config']==data.cfg
        assert m.get('compact_manifest_sha256',sha(meta))==sha(meta)
        for name in ('protocol.py','compact_runtime.py'):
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
                assert parent is None or r['parent']==parent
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
    result = out/f'{state}-results.csv'
    with result.open('w') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (out/f'{state}-provenance.json').write_text(json.dumps(dict(manifests=pins,
        bundle_sha256=sha(meta),production_proofs=proofs,numeric_sha256=sha(numeric),script_sha256=sha(Path(__file__)),results_sha256=sha(result),
        as_drawn_pp=dict(zip(data.refs,data.reference_pp)),unit_scores=scores),indent=2)+'\n')

if __name__=='__main__':
    compare(sys.argv[1])
