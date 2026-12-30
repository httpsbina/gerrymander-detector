"""Reproduce Hawaii's as-drawn geographic scores and report-mode gate."""
import csv
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
RELEASE=ROOT/'surcharge-selection/reference-release'
sys.path.insert(0,str(RELEASE))
from gate_checks import inspect
from protocol import Inputs, digest

def main():
    root=ROOT/'HI/tier-geography'
    cfg=json.loads((RELEASE/'states/HI.json').read_text())
    old=json.loads((root/'state-config.json').read_text())
    assert old['manual_edges']==cfg['manual_edges']
    pins={name:digest(root/name) for name in ('rook.csv','units.gpkg','component-edges.json','points.gpkg')}
    report=inspect(cfg,root)
    check=report['contiguity/cd120']
    assert check['status']=='pass' and len(check['reference_split_warnings'])==1
    data=Inputs(cfg,root,geography_only=True)
    labels=data.refs['cd120']
    scores=data.score_full(labels)
    scores.update(split_counties=data.splits(labels),maximum_population_deviation=data.deviation(labels))
    assert all(digest(root/name)==pin for name,pin in pins.items())
    with (root/'enacted-geographic-scores.csv').open('w',newline='') as stream:
        writer=csv.writer(stream);writer.writerow(('state','reference','metric','value'))
        for key,value in scores.items():writer.writerow(('HI','cd120',key,value))
    for name,obj in [('state-config.json',cfg),('report.json',report),('reference-score-receipt.json',
                     dict(reference='cd120',warning=check,source_hashes=pins,release=digest(RELEASE/'release.json'),
                          electoral_status='pending block votes and county controls',scores_sha256=digest(root/'enacted-geographic-scores.csv')))]:
        path=root/name
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(obj,indent=2)+'\n');tmp.replace(path)
if __name__=='__main__':main()
