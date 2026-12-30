"""Assemble a report-only Florida bundle from pinned precinct allocations and full geography."""
import gzip,json,os,sys,hashlib
from pathlib import Path
import pandas as pd

here=Path(__file__).resolve().parent
rollout=here.parent
sys.path.insert(0,str(rollout/'rdh-website'))
from report_gate import read_archive,inspect,digest
geo=rollout/'whole-block-bundles/FL'
controls=rollout/'county-controls/bundles/FL'
out=here/'FL-report'
out.mkdir(exist_ok=True)
ctrl=json.loads((geo/'controls.json').read_text())
for folder in [geo,controls]:
    entry=json.loads((folder/'controls.json').read_text())
    ctrl['sources'].update(entry['sources'])
    for name,sha in entry['files'].items():
        src=folder/name
        assert digest(src)==sha
        dst=out/name
        if dst.exists():assert digest(dst)==sha
        else:dst.symlink_to(os.path.relpath(src,out))
        ctrl['files'][name]=sha
base=pd.read_csv(geo/'resident_blocks.csv.gz',usecols=['block','population'],dtype={'block':str}).set_index('block',verify_integrity=True)
mapping=pd.read_csv(geo/'block_units.csv.gz',dtype=str).set_index('block',verify_integrity=True)
assert set(base.index)==set(mapping.index)
base['unit_id']=mapping.unit_id;base['county']=base.index.str[:5]
for year in ['2020','2024']:
    path=next((rollout/'rdh-website/FL').glob('*'+year+'*.zip'))
    pin=json.loads(Path(str(path)+'.receipt.json').read_text());assert digest(path)==pin['sha256']
    v=read_archive(path,year).set_index('GEOID20',verify_integrity=True)
    assert v.index.difference(base.index).empty
    v=v.reindex(base.index).replace(r'^\s*$',float('nan'),regex=True).apply(pd.to_numeric)
    for col in v.columns:
        unknown=v[col].isna() & base.population.gt(0)
        if year=='2024':
            assert list(v.index[unknown])==['120110306012003']
            audit=json.loads((here/'FL-broward-residual.json').read_text())
            assert audit['pl_voting_age_population']==0 and all(float(x['gap'])==0 for x in audit['county_results'].values())
        else: assert not unknown.any()
        base['pres'+year+('_D' if 'PRED' in col else '_R')]=v[col].fillna(0)
    ctrl['sources']['block_votes_'+year]=pin
f=out/'block_votes.csv.gz';base.to_csv(f,compression={'method':'gzip','mtime':0})
ctrl['files'][f.name]=digest(f);ctrl['sources']['block_votes']=dict(file=f.name,url=ctrl['sources']['block_votes_2024']['url'])
(out/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
cfg=json.loads((geo/'report-state-config.json').read_text())
checks=inspect(cfg,out)
(out/'report.json').write_text(json.dumps(checks,indent=2)+'\n')
print({k:v for k,v in checks.items() if v['status']!='pass'})
