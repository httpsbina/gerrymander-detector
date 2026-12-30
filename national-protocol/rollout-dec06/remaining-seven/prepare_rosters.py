import hashlib,json,os,sys
from pathlib import Path
here=Path(__file__).resolve().parent
for state in ('CT','IL','NH'):
    source=here.parent/'county-controls/bundles'/state
    dest=here/'inputs'/state
    dest.mkdir(parents=True,exist_ok=True)
    decision=here.parent/'dec09-decisions'
    evidence=json.loads((decision/f'battery-gates/{state}-legal-reference.json').read_text())
    ctl=source/'controls.json'
    assert hashlib.sha256(ctl.read_bytes()).hexdigest()==evidence['source_controls_sha256']
    ctrl=json.loads(ctl.read_text())
    name='compactness-roster.csv'
    roster=decision/f'{state}-compactness-unit-reference.csv'
    pin=hashlib.sha256(roster.read_bytes()).hexdigest()
    assert evidence['scoring_roster_sha256']==pin
    for filename,path in [(f,source/f) for f in ctrl['files']]+[(name,roster)]:
        destfile=dest/filename
        if not destfile.exists():destfile.symlink_to(os.path.relpath(path,dest))
    ctrl['files'][name]=pin
    ctrl['scoring_rosters']={evidence['plan']:name}
    (dest/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
