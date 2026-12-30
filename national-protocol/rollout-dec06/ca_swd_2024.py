"""Screen official SWDB candidate returns and its G24 precinct-to-block conversion."""
from pathlib import Path
import csv
import hashlib
import json
import numpy as np
import pandas as pd

root=Path(__file__).resolve().parent/'CA'
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
receipt={}
for name in ['swd-g24.html','swd-g24-conversions.html','G24_SOV_statewide_codebook.csv',
             'state_g24_sr_blk_map.csv','state_g24_sov_data_by_g24_srprec.zip']:
    rec=json.loads((root/(name+'.receipt.json')).read_text())
    assert rec['sha256']==sha(root/name)
    receipt[name]=rec
votes=pd.read_csv(root/'state_g24_sov_data_by_g24_srprec.zip',dtype=str)
lookup=pd.read_csv(root/'state_g24_sr_blk_map.csv',dtype={'BLOCK_KEY':str,'SRPREC_KEY':str,'FIPS':str})
census=pd.read_csv(root/'residents.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True)
official=pd.read_csv(root/'county-canvasses.csv',dtype={'county':str}).set_index('county',verify_integrity=True)
assert set(lookup.BLOCK_KEY)<=set(census.index)
assert (lookup.BLOCK_KEY.str[:5]==lookup.FIPS).all()
assert (lookup.SRPREC_KEY.str[:5]==lookup.FIPS).all()
assert not votes.SRPREC_KEY.duplicated().any()
shares=lookup.groupby('SRPREC_KEY').PCTSRPREC.sum()
assert (lookup.PCTSRPREC.between(0,100)).all()
active=shares[shares>0]
assert np.allclose(active,100,rtol=0,atol=1e-5)
codebook=pd.read_csv(root/'G24_SOV_statewide_codebook.csv').set_index('CONTEST')
assert 'Harris' in codebook.at['PRSDEM01','NAME'] and 'Trump' in codebook.at['PRSREP01','NAME']
offmap=~votes.SRPREC_KEY.isin(active.index)
recs=[]
for field,cert in [('PRSDEM01','pres2024_D'),('PRSREP01','pres2024_R')]:
    parsed=pd.to_numeric(votes[field],errors='coerce')
    masked=parsed.isna()
    for fips,sub in votes.groupby('FIPS'):
        idx=sub.index
        known=parsed[idx].sum()
        convertible=parsed[idx][~offmap[idx]].sum()
        target=official.at[fips,cert]
        recs.append(dict(county=fips,candidate=field,certified=int(target),known_precinct_votes=int(known),
                         known_without_conversion=int(known-convertible),masked_or_missing=int(masked[idx].sum()),
                         gap_before_allocation=int(target-known),gap_vs_convertible=int(target-convertible)))
screen=pd.DataFrame(recs)
screen.to_csv(root/'swd-2024-county-screen.csv',index=False)
missing=census.index.difference(lookup.BLOCK_KEY.unique())
summary=dict(source='Statewide Database, California’s official redistricting database',
             scope='Screen of precinct candidate votes and registration-weighted block conversion. No candidate block counts certified.',
             inputs=receipt,conversion_unique_blocks=lookup.BLOCK_KEY.nunique(),outside_2020_census=0,
             census_blocks_without_conversion=len(missing),populated_blocks_without_conversion=int((census.loc[missing].population>0).sum()),
             residents_in_blocks_without_conversion=int(census.loc[missing].population.sum()),
             counties=len(official),totals=screen.groupby('candidate').sum(numeric_only=True).to_dict('index'))
(root/'swd-2024-source-review.json').write_text(json.dumps(summary,indent=2))

# Preserve fractional contributions and explicit missingness for inspection.
# A block with a suppressed contributor has only a lower bound for the known
# contribution. An absent block has no estimate at all.
joined=lookup.merge(votes[['SRPREC_KEY','PRSDEM01','PRSREP01']],on='SRPREC_KEY',how='left',validate='many_to_one')
out=pd.DataFrame(index=census.index)
for field in ('PRSDEM01','PRSREP01'):
    v=pd.to_numeric(joined[field],errors='coerce')
    contribution=v*joined.PCTSRPREC/100
    known=contribution.groupby(joined.BLOCK_KEY).sum(min_count=1)
    incomplete=(v.isna() & joined.PCTSRPREC.gt(0)).groupby(joined.BLOCK_KEY).any()
    out[field+'_known_contribution']=known
    out[field+'_incomplete']=incomplete.reindex(out.index,fill_value=True)
    totals=screen.loc[screen.candidate==field].set_index('county')
    expected=totals.known_precinct_votes-totals.known_without_conversion
    actual=known.groupby(known.index.str[:5]).sum().reindex(expected.index,fill_value=0)
    np.testing.assert_allclose(actual,expected,rtol=0,atol=0.01)
out.to_csv(root/'swd-2024-provisional-block-contributions.csv.gz',compression={'method':'gzip','mtime':0})
