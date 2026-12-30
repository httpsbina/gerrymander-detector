"""Independent floor audit. Bypass the exact-reference cache used during sampling."""
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import numpy as np

out = Path(__file__).resolve().parent
rollout = out.parent
national = rollout.parent
sys.path.insert(0, str(rollout/'population-release'))
from compact_runtime import NumericShapes

def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def write(path, rows):
    with path.open('w') as stream:
        w = csv.DictWriter(stream, fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)

with (national/'status.csv').open() as f:
    enrolled = sorted(r['state'] for r in csv.DictReader(f) if r['tier']=='baseline' and r['enrollment']=='enrolled')
floors = []
plans = []
for state in enrolled:
    paths = [rollout/'county-controls/mmap-bundles'/state/'bundle', rollout/'state-capacity'/state/'bundle']
    bundle = next(b for b in paths if (b/'manifest.json').is_file())
    m = json.loads((bundle/'manifest.json').read_text())
    def load(name):
        p = bundle/(name+'.npy')
        assert digest(p) == m['arrays'][p.name]
        return np.load(p, mmap_mode='r')
    shapes = NumericShapes(load, m['correction_sizes'])
    k = m['districts']
    updated = []
    for i, reference in enumerate(m['references']):
        labels = load('reference_'+str(i))
        assert len(labels)==len(shapes.area) and np.array_equal(np.unique(labels), np.arange(k))
        pp = float(np.mean([shapes.compactness(labels,j) for j in range(k)]))
        updated.append(pp)
        plans.append(dict(state=state,plan=reference,prior_reference_score=m['reference_pp'][i],unit_geometry_score=pp,units=len(labels),manifest_sha256=digest(bundle/'manifest.json')))
    old = m['pp_floor']
    assert old == min(m['reference_pp'])
    new = min(updated)
    floors.append(dict(state=state,comparison='enrolled production floor',old=old,new=new,change=new-old,over_005=abs(new-old)>.005))
for state in ('NH','IL','CT'):
    folder=rollout/'county-controls/bundles'/state
    assert json.loads((folder/'controls.json').read_text())['reference_plans_current_first']==['cd120']
    with (out/f'{state}-reference-labels.csv').open() as f:
        replacements={}
        for r in csv.DictReader(f):
            assert replacements.setdefault(r['unit_id'],r['sensitivity_district'])==r['sensitivity_district']
    with sqlite3.connect(f"file:{folder/'units.gpkg'}?mode=ro",uri=True) as db:
        roster=list(db.execute('SELECT unit_id,cd120 FROM units ORDER BY unit_id'))
    assert set(replacements)=={unit for unit,label in roster if label=='ZZ'}
    write(out/f'{state}-compactness-unit-reference.csv', [dict(unit_id=uid,as_drawn=label,compactness_district=replacements.get(uid,label)) for uid,label in roster])
    sensitivity=json.loads((out/f'{state}-sensitivity.json').read_text())
    old,new=sensitivity['as_drawn'],sensitivity['nearest_defined']
    floors.append(dict(state=state,comparison='prospective unit reference versus as drawn',old=old,new=new,change=new-old,over_005=abs(new-old)>.005))
write(out/'compactness-floors.csv',floors)
write(out/'enrolled-reference-scores.csv',plans)
