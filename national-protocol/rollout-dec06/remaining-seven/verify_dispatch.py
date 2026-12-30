import hashlib,json,sys
from pathlib import Path
here=Path(__file__).resolve().parent;r=here.parent
for state in sys.argv[1:]:
    f=here/f'{state}-gate.json';g=json.loads(f.read_text())
    assert all(v['status']=='pass' for v in g['checks'].values())
    release=here/'legal-release' if state in ('IL','CT','NH') else r/'surcharge-selection/reference-release'
    p=r.parent/'pilot-runs/1.0.4'/state/'enrollment'/g['identity']['inputs']['controls.json']/g['adjustments']['file']
    with p.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==g['adjustments']['sha256']
    if state in ('IL','CT','NH'):
        proof=json.loads((r/'dec09-decisions/battery-gates'/f'{state}-legal-reference.json').read_text())
        assert abs(g['compactness_floor']-proof['unit_compactness'])<1e-12
        assert g['reference_warnings']['cd120']==proof['as_drawn_contiguity']['warnings']
    route=dict(release=str(release.relative_to(r)),source='remaining-seven/inputs',gate=str(f.relative_to(r)))
    (r/'county-controls/production-routes'/f'{state}.json').write_text(json.dumps(route,indent=2)+'\n')
