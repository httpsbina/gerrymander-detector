"""Locate and verify the exact sampling units used to project the enacted plans."""
import hashlib
import json
from pathlib import Path
from parity_panel import ROOT, POSTER, sha


def geometry_source(state):
    roll=ROOT/'rollout-dec06'
    controls=roll/'county-controls'
    early=state in ('NC','AL')
    b=(roll/'state-capacity' if early else controls/'mmap-bundles')/state/'bundle'
    route=controls/'production-routes'/f'{state}.json'
    source=controls/'bundles'
    if early:
        source=ROOT/'pilot-data'
    elif state=='CA':
        source=roll/'overnight-bundles'
    elif route.exists():
        source=roll/json.loads(route.read_text())['source']
    manifest=b/'manifest.json'
    meta=json.loads(manifest.read_text())
    name=meta['config']['units']
    units=source/state/name
    expected=meta['input_hashes'][name]
    h=hashlib.sha256()
    with units.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            h.update(chunk)
    assert h.hexdigest()==expected,units
    order=json.loads((POSTER/'code/reference-order.json').read_text())[state]
    assert meta['references']==order[::-1]
    for i in range(2):
        key=f'reference_{i}.npy'
        assert sha(b/key)==meta['arrays'][key]
    proof=ROOT/'enacted-results'/f'{state}-baseline-provenance.json'
    if proof.exists():
        assert sha(manifest)==json.loads(proof.read_text())['bundle_sha256']
    return units,b,order,expected


if __name__=='__main__':
    for state in 'AL CA FL LA NC OH TN TX UT'.split():
        units,b,order,pin=geometry_source(state)
        print(state,units.relative_to(ROOT),pin[:12])
