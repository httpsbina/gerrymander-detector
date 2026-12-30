"""Re-run CA's presidential electoral gate using the merged prospective release."""
from pathlib import Path
import json
import sys
import subprocess
import numpy as np
import pandas as pd

root=Path(__file__).resolve().parent
folder=root/'CA'
release=root/'surcharge-selection/release-src'
sys.path.insert(0,str(release))
from protocol import apply_registration_zeros, digest, P
from gate_checks import inspect
from vote_reconciliation import reconcile

pins=json.loads((release/'release.json').read_text())
assert P['version']=='1.0.4' and all(digest(release/n)==h for n,h in pins['files'].items())
sources={}
control=dict(state='CA',sources={},files={})
for key,name in [('registration','state_g24_registration_by_block20.zip'),('conversion','state_g24_sr_blk_map.csv'),('voters','state_g24_voters_by_block20.zip')]:
    receipt=json.loads((folder/(name+'.receipt.json')).read_text())
    control['sources']['registration_zero_'+key]=dict(file=name,url=receipt['url'])
    control['files'][name]=receipt['sha256']
    sources[name]=receipt
prior=json.loads((folder/'swd-2024-county-gate.json').read_text())
for n,h in prior['inputs'].items():assert digest(folder/n)==h
blocks=pd.read_csv(folder/'residents.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True)[['population']]
blocks['county']=blocks.index.str[:5]
raw=pd.read_csv(folder/'swd-2024-provisional-block-contributions.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True)
assert set(blocks.index)==set(raw.index)
canvass=pd.read_csv(folder/'county-canvasses.csv',dtype={'county':str}).set_index('county',verify_integrity=True)
fields=['pres2024_D','pres2024_R']
controls=json.loads((root.parent/'pilot-data/CA/controls.json').read_text())
for field,col in zip(fields,['PRSDEM01','PRSREP01']):
    known=raw[col+'_known_contribution'].copy()
    merced=known.index.str.startswith('06047')
    correction=prior['details'][field]['documented']
    known.loc[merced]+=correction*known.loc[merced]/known.loc[merced].sum()
    blocks[field]=known.mask(raw[col+'_incomplete'])
filled,ledger=apply_registration_zeros(control,folder,blocks)
_,report=reconcile(filled,canvass,controls['certified_votes'],P['vote_gate'],fields)
roster=filled.loc[ledger,['population','county',*fields]]
roster.to_csv(folder/'swd-2024-registration-zero-ledger-104.csv.gz',compression={'method':'gzip','mtime':0})
unresolved=filled[fields].isna().mul(filled.population.gt(0),axis=0).groupby(filled.county).sum()
unresolved.loc[unresolved.any(axis=1)].to_csv(folder/'swd-2024-unresolved-by-county-104.csv')
enrollment=inspect(json.loads((release/'states/CA.json').read_text()),root.parent/'pilot-data/CA')
out=dict(protocol=P['version'],commit=subprocess.check_output(['git','-C',str(release),'rev-parse','HEAD'],text=True).strip(),
         rule_inputs=sources,zero_blocks=len(ledger),zero_population=int(roster.population.sum()),
         missing_populated_per_candidate=unresolved.sum().to_dict(),calibration_flags=report['flags'],
         status='blocked' if report['flags'] else 'pass',bundle_checks=enrollment,
         ledger_sha256=digest(folder/'swd-2024-registration-zero-ledger-104.csv.gz'),
         prior_county_gate_sha256=digest(folder/'swd-2024-county-gate.json'))
(folder/'swd-2024-electoral-gate-104.json').write_text(json.dumps(out,indent=2)+'\n')
print(out['zero_blocks'],out['zero_population'],out['missing_populated_per_candidate'],out['calibration_flags'])
