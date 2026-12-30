"""Build the 2020 block bundle from the official 2021 redistricting database."""
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd

root=Path(__file__).resolve().parent
src=root/'CA'
out=src/'electoral-104'
bundle=out/'bundle'
bundle.mkdir(parents=True,exist_ok=True)
release=root/'surcharge-selection/release-src'
sys.path.insert(0,str(release))
from protocol import P,digest,raw_blocks,validate_roster,county_calibration
from vote_reconciliation import reconcile
from gate_checks import inspect

def publish_link(path):
    dest=bundle/path.name
    if not dest.exists():
        os.link(path,dest)
    if digest(path)!=digest(dest):raise ValueError(f'Stale bundle dependency: {dest}')

legacy=root.parent/'pilot-data/CA'
ctl=json.loads((legacy/'controls.json').read_text())
for name,pin in ctl['files'].items():
    assert digest(legacy/name)==pin
    publish_link(legacy/name)
name='state_g20_SOV_by_2020_Blocks_csv.zip'
receipt=json.loads((src/(name+'.receipt.json')).read_text())
assert digest(src/name)==receipt['sha256']
with ZipFile(src/name) as archive:
    with archive.open('state_g20_SOV_by_2020_Blocks.csv') as stream:
        raw=pd.read_csv(stream,dtype={'BLOCK20':str,'COUNTY20':str},usecols=['BLOCK20','ELECTION','COUNTY20','PRSDEM01_G20','PRSREP01_G20'])
raw=raw.set_index('BLOCK20',verify_integrity=True).rename(columns={'PRSDEM01_G20':'pres2020_D','PRSREP01_G20':'pres2020_R'})
assert raw.ELECTION.eq('g20').all() and (raw.index.str[2:5]==raw.COUNTY20).all()
fields=['pres2020_D','pres2020_R']
res=pd.read_csv(legacy/'resident_blocks.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True)
assert raw.index.difference(res.index).empty and res.index.difference(raw.index).empty
frame=res[['population']].join(raw[fields],validate='one_to_one')
frame['county']=frame.index.str[:5]
assert frame[fields].notna().all().all() and (frame[fields]>=0).all().all()
returns=pd.read_csv(legacy/'county_returns.csv',dtype={'county':str}).set_index('county',verify_integrity=True)
adjusted,gate=reconcile(frame,returns,ctl['certified_votes'],P['vote_gate'],fields)
if gate['flags']:raise ValueError(gate['flags'])
for f in fields:
    np.testing.assert_allclose(adjusted[f].groupby(frame.county).sum().sort_index(),returns[f].sort_index(),rtol=0,atol=P['vote_gate']['absolute_votes'])
pd.DataFrame(gate['factors']).to_csv(out/'2020-county-adjustments.csv',index=False)
frame[fields]=adjusted[fields]
frame.to_csv(out/'2020-blocks.csv.gz',compression={'method':'gzip','mtime':0})
# The combined gate input preserves the 2020 raw counts, so ordinary adjustments replay.
y24=pd.read_csv(out/'2024-blocks.csv.gz',dtype={'block':str,'county':str},float_precision='round_trip').set_index('block',verify_integrity=True)
assert set(y24.index)==set(raw.index) and y24.population.eq(res.population.reindex(y24.index)).all()
both=y24.join(raw[fields],validate='one_to_one')
both.to_csv(bundle/'block_votes.csv.gz',compression={'method':'gzip','mtime':0})
ctl['sources']['block_votes']=dict(file='block_votes.csv.gz',url=receipt['url'],dataset='G20 official SOV and G24 documented placement')
ctl['files']['block_votes.csv.gz']=digest(bundle/'block_votes.csv.gz')
for key,filename in [('registration','state_g24_registration_by_block20.zip'),('conversion','state_g24_sr_blk_map.csv'),('voters','state_g24_voters_by_block20.zip')]:
    publish_link(src/filename)
    rr=json.loads((src/(filename+'.receipt.json')).read_text())
    ctl['sources']['registration_zero_'+key]=dict(file=filename,url=rr['url'])
    ctl['files'][filename]=rr['sha256']
(bundle/'controls.json').write_text(json.dumps(ctl,indent=2)+'\n')
block=raw_blocks(ctl,bundle)
validate_roster(ctl,bundle,block)
both_checked,_=county_calibration(ctl,bundle,block)
np.testing.assert_allclose(both_checked[fields],adjusted.loc[both_checked.index],rtol=0,atol=P['vote_gate']['absolute_votes'])
checks=inspect(json.loads((release/'states/CA.json').read_text()),bundle)
assert checks['county_votes']['status']=='pass' and checks['block_population']['status']=='pass'
(out/'combined-gate.json').write_text(json.dumps(checks,indent=2)+'\n')
result=dict(commit=subprocess.check_output(['git','-C',str(release),'rev-parse','HEAD'],text=True).strip(),g20_source=receipt,
            blocks=len(frame),population=int(frame.population.sum()),missing_candidate_values=int(raw[fields].isna().sum().sum()),
            raw=raw[fields].sum().to_dict(),certified={f:ctl['certified_votes'][f] for f in fields},county_decisions=len(gate['factors']),
            flags=gate['flags'],block_hash=digest(out/'2020-blocks.csv.gz'),combined_input_hash=ctl['files']['block_votes.csv.gz'],
            g24_placement_sha256=digest(out/'result.json'),combined_county_decisions=len(returns)*4)
(out/'2020-gate.json').write_text(json.dumps(result,indent=2)+'\n')
print(result)
