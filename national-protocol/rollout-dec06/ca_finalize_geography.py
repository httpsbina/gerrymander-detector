"""Verify the legislature assignment and run California's prospective gate with sourced water edges."""
import json
import os
import sys
from pathlib import Path

import pandas as pd

R=Path(__file__).resolve().parent
CA=R/'CA'
O=CA/'overnight-combined'
release=R/'surcharge-selection/release-src'
sys.path.insert(0,str(release))
from protocol import digest
from gate_checks import inspect
from campaign import runtime_identity

def save(path,obj):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj,indent=2)+'\n')
    tmp.replace(path)

def run():
    audit=json.loads((CA/'overnight-water-evidence.json').read_text())
    assert audit['remaining_state_components']==1 and not audit['reference_issues']
    assert len(audit['nearest'])==4 and all(len(row['tied_pairs'])==1 for row in audit['nearest'])
    official=pd.read_csv(CA/'ab604-equivalency',header=None,names=['block','district'],dtype=str).set_index('block',verify_integrity=True)
    census=pd.read_csv(CA/'cd120-blocks.csv.gz',dtype=str).set_index('block',verify_integrity=True)
    assert len(official)==len(census)==519723 and official.index.symmetric_difference(census.index).empty
    differences=official.district.astype(int).ne(census.cd120.reindex(official.index).astype(int))
    if differences.any():raise ValueError(f'{differences.sum()} AB 604 assignment differences')
    ctrl=json.loads((O/'controls.json').read_text())
    cfg=json.loads((release/'states/CA.json').read_text())
    source=CA/'overnight-water-evidence.json'
    dest=O/'water-edges.json'
    dest.write_bytes(source.read_bytes())
    ctrl['files'][dest.name]=digest(dest)
    for p in [CA/'ab604-equivalency',*[(R/'ferry-audit'/name) for name in ('island-access-study.pdf','farallon-access.html','nps-island-schedules.html','ca-named-islands.geojson','terminals.csv','segments.csv','operator-segments.csv','operators.csv','catalina-public-service.html')]]:
        pin=json.loads(Path(str(p)+'.receipt.json').read_text())
        if digest(p)!=pin['sha256']:raise ValueError(p.name)
        if not (O/p.name).exists():os.link(p,O/p.name)
        ctrl['files'][p.name]=pin['sha256']
    cfg['manual_edges']=[dict(left=r['left'],right=r['right'],evidence=dest.name) for r in audit['candidates']]
    cfg['reference_plans']=['cd120','cd119']
    cfg['population_source']='official_prison_adjusted'
    ctrl['verified_manual_edges']=cfg['manual_edges']
    ctrl['sources']['plan_history']=dict(file='ab604-equivalency',url=json.loads((CA/'ab604-equivalency.receipt.json').read_text())['url'])
    save(O/'controls.json',ctrl)
    save(CA/'overnight-state-config.json',cfg)
    report=inspect(cfg,O)
    try:runtime_identity();report['runtime']={'status':'pass'}
    except ValueError as exc:report['runtime']={'status':'fail','reason':str(exc)}
    save(O/'final-gate.json',report)
    print('checks',len(report),'manual_edges',len(cfg['manual_edges']),'failures',{k:v for k,v in report.items() if v['status']!='pass'})
    if all(v['status']=='pass' for v in report.values()):
        save(release/'states/CA.json',cfg)
if __name__=='__main__':run()
