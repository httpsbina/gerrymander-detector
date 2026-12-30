"""Verify file hashes, chained receipts, final assignment and restoration of the saved RNG."""
from pathlib import Path
import hashlib,json,pickle,random,sys
import numpy as np
here=Path(__file__).resolve().parent
runs=here.parents[1]/'pilot-runs/1.0.4'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(folder):
    segments=sorted(p for p in folder.iterdir() if p.is_dir() and p.name.isdigit())
    parent=None;identity=None;labels={}
    for k,seg in enumerate(segments,1):
        f=seg/'receipt.json';r=json.loads(f.read_text())
        assert r['end']==int(seg.name)==k*100 and r['parent']==parent
        assert set(r['files'])=={'state.pkl','trace.csv','deltas.jsonl'}
        assert all(digest(seg/name)==h for name,h in r['files'].items())
        if identity is None:identity=r['identity']
        assert r['identity']==identity and identity['chain']==int(folder.name.split('-')[-1])
        with (seg/'deltas.jsonl').open() as stream:
            for line in stream:labels.update({int(k):v for k,v in json.loads(line).items()})
        parent=digest(f)
    if segments:
        assert identity['run']==json.loads((folder.parent/'identity.json').read_text())
        with (segments[-1]/'state.pkl').open('rb') as stream:assignment,state=pickle.load(stream)
        np.testing.assert_array_equal(assignment,[labels[i] for i in range(len(assignment))])
        rng=random.Random();rng.setstate(state);assert rng.getstate()==state
        return dict(step=int(segments[-1].name),receipt_sha256=parent,rng_sha256=hashlib.sha256(repr(state).encode()).hexdigest())
if __name__=='__main__':
    out={str(folder.relative_to(runs)):check(folder) for state in sys.argv[1:] for folder in sorted((runs/state).glob('*/chain-*')) if folder.is_dir()}
    print(json.dumps(out,indent=2))
