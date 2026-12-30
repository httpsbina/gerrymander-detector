"""Apply the sealed 1.0.3 county reconciliation to SWDB's known 2024 block contributions."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
from protocol import P,digest
from vote_reconciliation import reconcile,write_adjustments

p=ROOT/'CA'
source=json.loads((p/'swd-2024-source-review.json').read_text())
files=dict(source['inputs'])
name='state_g24_sov_data_by_g24_svprec.zip'
files[name]=json.loads((p/(name+'.receipt.json')).read_text())
for name,receipt in files.items():assert digest(p/name)==receipt['sha256']
ctl=pd.read_csv(p/'county-canvasses.csv',dtype={'county':str}).set_index('county',verify_integrity=True)
fields={'pres2024_D':'PRSDEM01','pres2024_R':'PRSREP01'}
sr=pd.read_csv(p/'state_g24_sov_data_by_g24_srprec.zip',dtype=str).query("FIPS=='06047'").set_index('SRPREC',verify_integrity=True)
sv=pd.read_csv(p/'state_g24_sov_data_by_g24_svprec.zip',dtype=str).query("FIPS=='06047'").set_index('SVPREC',verify_integrity=True)
parts=sv[sv.index.str.fullmatch(r'\d+A?')].copy()
parts['base']=parts.index.str.rstrip('A')
assert set(sr.index)==set(parts.base) and parts.groupby('base').size().eq(2).all()
assert set(sv.index)-set(parts.index)=={s for s in sv.index if ('TOT' in s or s.startswith('SOV_'))}
assert 'masked' in (p/'swd-g24.html').read_text().lower()
census=pd.read_csv(p/'residents.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True)
lookup=pd.read_csv(p/'state_g24_sr_blk_map.csv',usecols=['BLOCK_KEY'],dtype=str)
missing=census.loc[census.index.difference(lookup.BLOCK_KEY)];pop=missing.loc[missing.population>0,'population']
raw=pd.read_csv(p/'swd-2024-provisional-block-contributions.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True)
assert set(raw.index)==set(census.index)
policy=P['vote_gate']; rows=[];evidence={}; result=pd.DataFrame(index=raw.index);factor_table=[];full_flags={}
state_controls={'pres2024_D':9276179,'pres2024_R':6081697}
for field,col in fields.items():
    assert int(ctl[field].sum())==state_controls[field]
    certified=int(ctl.at['06047',field])
    assert int(sv.at['CNTYTOT',col])==int(sv.at['SOVTOT',col])==certified
    numeric=pd.to_numeric(sr[col],errors='coerce')
    assert sr.loc[numeric.isna(),col].eq('***').all()
    sums=pd.to_numeric(parts[col],errors='coerce').groupby(parts.base).sum(min_count=2)
    both=sums.notna() & numeric.notna()
    assert np.all(sums[both]==numeric[both]) and sums[numeric.isna()].isna().all()
    documented=certified-int(numeric.sum())
    full=census[['population']].copy()
    full['county']=full.index.str[:5]
    full[field]=raw[col+'_known_contribution']
    supported=full.loc[full[field].notna()].copy()
    totals=supported.groupby('county')[field].sum()
    assert set(totals.index)==set(ctl.index)
    # Published crosswalk percentages are rounded. Verify the geographic
    # contribution against those very percentages, independently of the canvass.
    weights=pd.read_csv(p/'state_g24_sr_blk_map.csv',usecols=['FIPS','SRPREC_KEY','PCTSRPREC'],dtype={'FIPS':str,'SRPREC_KEY':str})
    weights=weights.loc[weights.FIPS=='06047'].groupby('SRPREC_KEY').PCTSRPREC.sum()/100
    merced=numeric.copy();merced.index=sr.SRPREC_KEY
    assert merced[~merced.index.isin(weights.index)].fillna(0).eq(0).all()
    assert abs(totals['06047']-(weights*merced).sum())<policy['absolute_votes']
    before=supported[field].copy()
    mask=supported.county.eq('06047')
    supported.loc[mask,field]+=documented*supported.loc[mask,field]/totals['06047']
    adjusted,report=reconcile(supported,ctl[[field]],state_controls,policy,[field])
    assert not report['flags'],report['flags']
    result[field]=adjusted[field]
    factor_table.extend(report['factors'])
    for c in ctl.index:
        target=int(ctl.at[c,field]);gap=target-totals[c]
        material=abs(gap)>policy['county_votes'] and abs(gap)>target*policy['county_fraction']
        doc=documented if c=='06047' else 0
        assert not material or doc!=0
        post=adjusted.loc[supported.county==c,field].sum()
        rows.append(dict(county=c,name=ctl.at[c,'name'],candidate=col,raw=totals[c],certified=target,raw_gap=gap,
                         material_before_correction=material,documented_signed_correction=doc,
                         routine_adjustment=gap-doc,post_adjustment=post,residual=post-target,status='pass'))
    evidence[field]=dict(precincts=len(sr),explicit_masked=int(numeric.isna().sum()),
                         crosschecked_unsuppressed_pairs=int(both.sum()),documented=documented,
                         statewide_signed_gap=state_controls[field]-before.sum(),
                         statewide_change_pct=100*abs(state_controls[field]-before.sum())/state_controls[field])
    assert evidence[field]['statewide_change_pct']<=100*policy['state_fraction']
    # Run the unabridged input check separately, preserving unresolved populated blocks.
    full.loc[mask.index,field]=supported[field]
    full.loc[raw[col+'_incomplete'],field]=np.nan
    _,full_report=reconcile(full,ctl[[field]],state_controls,policy,[field])
    full_flags[field]=full_report['flags']
    full[field]=raw[col+'_known_contribution']
    write_adjustments(p/f'swd-2024-{field}-adjustments.csv.gz',full,result[[field]])
pd.DataFrame(rows).to_csv(p/'swd-2024-county-gate.csv',index=False)
pd.DataFrame(factor_table).to_csv(p/'swd-2024-county-factors.csv',index=False)
result.to_csv(p/'swd-2024-county-calibrated-known-support.csv.gz',compression={'method':'gzip','mtime':0})
out=dict(protocol=P['version'],policy=policy,county_gate='pass',county_gate_scope='known convertible candidate votes',county_candidate_passes=len(rows),
         documented_cause='Merced precinct masking; all 729 SR precincts paired with both original SV components, published county and SOV totals agree with certified controls',
         details=evidence,full_input_flags=full_flags,missing_populated_blocks=len(pop),residents=int(pop.sum()),
         source_receipts=files,inputs={n:digest(p/n) for n in ['county-canvasses.csv','residents.csv.gz','swd-2024-provisional-block-contributions.csv.gz']})
(p/'swd-2024-county-gate.json').write_text(json.dumps(out,indent=2))
print(out['details'],out['full_input_flags'],len(pop),int(pop.sum()))
