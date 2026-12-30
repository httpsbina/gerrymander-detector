"""Compare RI's enacted scores with each tier's confirmed sample."""
import csv
import hashlib
import json
import statistics
from pathlib import Path

out = Path(__file__).resolve().parent
national = out.parents[1]
source = out.parent / 'RI/enacted-scores.csv'
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

with source.open() as stream:
    scores = {r['metric']:float(r['value']) for r in csv.DictReader(stream)}
results = []
pins = {}
for version, tier in [('1.0.3','baseline'),('1.0.4','compactness'),('1.0.4','counties')]:
    run = national/'pilot-runs'/version/'RI'/tier
    audit = run/'audits/00003000'
    manifest = json.loads((audit/'manifest.json').read_text())
    assert manifest['status'] == 'frozen' and manifest['steps'] == 3000
    assert manifest['inputs']['controls.json'] == sha(national/'pilot-data/RI/controls.json')
    assert sha(audit/'diagnostics.csv') == manifest['diagnostics_sha256']
    burn = manifest['protocol']['burn_in']
    samples = {metric:[] for metric in scores}
    for i, head in enumerate(manifest['chain_heads']):
        parent = None
        for end in range(100,3001,100):
            part = run/f'chain-{i}'/f'{end:08d}'
            receipt = json.loads((part/'receipt.json').read_text())
            assert parent is None or receipt['parent'] == parent
            assert receipt['end'] == end and receipt['identity']['chain'] == i
            assert sha(part/'trace.csv') == receipt['files']['trace.csv']
            parent = sha(part/'receipt.json')
            with (part/'trace.csv').open() as f:
                rows = list(csv.DictReader(f))
            assert [int(r['step']) for r in rows] == list(range(end-99,end+1))
            for r in rows:
                if int(r['step']) > burn:
                    for key in scores:
                        samples[key].append(float(r[key]))
        assert parent == head
    for metric, values in samples.items():
        x = scores[metric]
        n = len(values)
        assert n == 20000
        below = sum(v < x for v in values)
        tied = values.count(x)
        results.append(dict(tier=tier,version=version,metric=metric,enacted=x,n=n,median=statistics.median(values),below=below,tied=tied,above=n-below-tied,percent_at_or_below=100*(below+tied)/n))
    pins[tier] = sha(audit/'manifest.json')
with (out/'RI-results.csv').open('w') as f:
    w = csv.DictWriter(f,fieldnames=results[0]); w.writeheader(); w.writerows(results)
(out/'RI-provenance.json').write_text(json.dumps(dict(manifests=pins,enacted_scores_sha256=sha(source),results_sha256=sha(out/'RI-results.csv')),indent=2)+'\n')
