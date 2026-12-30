"""Join independently verified geography and amended county votes, then run the release gate."""
import json
import os
from pathlib import Path
import sys

import pandas as pd

R=Path(__file__).resolve().parent
P=R/'CA'
G=P/'overnight-geography'
E=P/'overnight-electoral'
O=P/'overnight-combined'
sys.path.insert(0,str(R/'surcharge-selection/release-src'))
from protocol import digest
from gate_checks import inspect


def run():
    if not (G/'report.json').exists():
        raise ValueError('Geography build has no completed report')
    O.mkdir(exist_ok=True)
    gc=json.loads((G/'controls.json').read_text())
    ec=json.loads((E/'controls.json').read_text())
    assert gc['pl94_resident_total']==ec['pl94_resident_total']
    ctrl=ec.copy()
    for key in ('reference_plans_current_first','mid_decade_redraw','verified_manual_edges','population_basis','congressional_population_total'):
        ctrl[key]=gc[key]
    for key in ('plan_history','topology','adjusted_population'):
        ctrl['sources'][key]=gc['sources'][key]
    geofiles=['rook.csv','units.gpkg','points.gpkg','geography-sources.json','adjusted_population.csv','block_units.csv.gz','components.json']
    ctrl['files']=dict(ec['files'])
    for folder,names,pins in [(E,list(ec['files']),ec['files']),(G,geofiles,gc['files'])]:
        for name in names:
            if name=='block_votes.csv.gz':continue
            assert digest(folder/name)==pins[name]
            if not (O/name).exists():os.link(folder/name,O/name)
            assert digest(O/name)==pins[name]
            ctrl['files'][name]=pins[name]
    assert digest(E/'block_votes.csv.gz')==ec['files']['block_votes.csv.gz']
    votes=pd.read_csv(E/'block_votes.csv.gz',dtype={'block':str,'county':str},float_precision='round_trip').set_index('block',verify_integrity=True)
    mapping=pd.read_csv(G/'block_units.csv.gz',dtype=str).set_index('block',verify_integrity=True)
    assert votes.index.symmetric_difference(mapping.index).empty
    votes['unit_id']=mapping.unit_id
    votes.to_csv(O/'block_votes.csv.gz',compression={'method':'gzip','mtime':0})
    ctrl['files']['block_votes.csv.gz']=digest(O/'block_votes.csv.gz')
    (O/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
    checks=inspect(json.loads((R.parent/'states/CA.json').read_text()),O)
    (O/'gate.json').write_text(json.dumps(checks,indent=2)+'\n')
    print({k:v for k,v in checks.items() if v['status']!='pass'})

if __name__=='__main__':run()
