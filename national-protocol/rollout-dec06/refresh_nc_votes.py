"""Replace NC county-only votes from pinned raw data, retaining geography and the prior snapshot."""
from pathlib import Path
import shutil,json,sys
import pandas as pd
from county_only import documented,N,R,FIELDS
from protocol import digest

raw=N/'pilot-inputs/NC'
out=N/'pilot-data/NC'
p=R/'NC'
contract=json.loads((out/'controls.json').read_text())
old=p/'before-full-county-only'
old.mkdir(exist_ok=True)
for f in [out/'controls.json',out/'block_votes.csv.gz',p/'documented-county-only.csv.gz',p/'enrollment-gate.json']:
    if not (old/f.name).exists():shutil.copyfile(f,old/f.name)
assert digest(raw/'block_votes.csv.gz')==json.loads((raw/'vote_gate.json').read_text())['block_votes_sha256']
blocks=pd.read_csv(raw/'block_votes.csv.gz',dtype={'GEOID20':str},float_precision='round_trip').set_index('GEOID20',verify_integrity=True)
blocks['county']=blocks.index.str[:5]
adjusted=documented(blocks,p)
data=pd.read_csv(out/'block_votes.csv.gz',dtype={'block':str,'county':str},float_precision='round_trip').set_index('block',verify_integrity=True)
assert set(data.index)==set(blocks.index)
for src,dst in zip(FIELDS,['pres2020_D','pres2020_R','pres2024_D','pres2024_R']):
    data[dst]=adjusted[src]
tmp=out/'county-refresh.tmp.gz'
data.to_csv(tmp,index_label='block',compression={'method':'gzip','mtime':0})
tmp.replace(out/'block_votes.csv.gz')
for name in ['documented-county-only.csv.gz','county-only-components.csv']:
    shutil.copyfile(p/name,out/name)
for name in ['block_votes.csv.gz','documented-county-only.csv.gz','county-only-components.csv']:
    contract['files'][name]=digest(out/name)
(out/'controls.tmp').write_text(json.dumps(contract,indent=2))
(out/'controls.tmp').replace(out/'controls.json')
