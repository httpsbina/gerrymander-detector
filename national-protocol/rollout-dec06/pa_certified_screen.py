"""Compare each source separately to pinned PA county canvasses when available."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from acquire import ROOT

N = ROOT.parent
p = ROOT / 'PA'
policy = json.loads((N/'protocol.json').read_text())['vote_gate']
sources = pd.read_csv(p/'precinct-source-comparison.csv', dtype={'county':str})
blocks = pd.read_csv(N/'pilot-inputs/PA/block_votes.csv.gz', dtype={'GEOID20':str})
fields = {'G20PREDBID':'BIDEN','G20PRERTRU':'TRUMP'}
votes = blocks.groupby(blocks.GEOID20.str[:5])[list(fields)].sum().rename(columns=fields)
sources['rdh_blocks'] = [votes.loc[r.county,r.candidate] for r in sources.itertuples()]
ctrl = json.loads((N/'pilot-data/PA/controls.json').read_text())
from hashlib import sha256
path = N/'pilot-data/PA'/ctrl['sources']['county_returns']['file']
assert sha256(path.read_bytes()).hexdigest()==ctrl['files'][path.name]
official = pd.read_csv(path,dtype={'county':str}).set_index('county',verify_integrity=True)
assert set(official.index)==set(votes.index) and len(official)==67
# The approved category needs county membership from a pinned VEST source.
excluded_counties=set()
membership=ctrl['sources'].get('vest_pres2020_segregated_counties')
if membership:
    file=N/'pilot-data/PA'/membership['file']
    if sha256(file.read_bytes()).hexdigest()!=ctrl['files'][file.name]:raise ValueError('County roster hash mismatch')
    roster=pd.read_csv(file,dtype={'county':str})
    excluded_counties=set(roster.county)
    if len(roster)!=10 or len(excluded_counties)!=10 or not excluded_counties.issubset(official.index):
        raise ValueError('Ten distinct PA county IDs required')
records=[]
for candidate,field in [('BIDEN','pres2020_D'),('TRUMP','pres2020_R')]:
    if field in official:
        values=official[field]
        if values.isna().any() or (values<0).any() or (values%1!=0).any() or values.sum()!=ctrl['certified_votes'][field]:
            raise ValueError(f'Incomplete certified controls for {field}')
    for row in sources[sources.candidate==candidate].itertuples():
        target=official.at[row.county,field] if field in official else None
        for source in ('rdh_blocks','vest','precinct_bulk'):
            raw=getattr(row,source)
            gap=None if target is None else target-raw
            decision='untested'
            if gap is not None:
                decision='review' if abs(gap)>policy['county_votes'] and abs(gap)>policy['county_fraction']*target else 'within county threshold'
            excluded=None
            late_test='untested'
            if target is not None and excluded_counties:
                if row.county in excluded_counties and source=='rdh_blocks':
                    excluded=raw-target
                    late_test='apply signed county correction to modeled input'
                else:
                    late_test='normal county thresholds' if source=='rdh_blocks' else 'source comparison'
            records.append(dict(excluded_late_votes=excluded,rule5=late_test,county=row.county,candidate=candidate,source=source,raw=raw,certified=target,certified_minus_raw=gap,county_screen=decision))
assert len(records)==67*2*3
pd.DataFrame(records).to_csv(p/'certified-county-screen.csv',index=False)

# Identify excesses from the certified comparison first. Compare VEST to its own
# documentation independently of the block allocation and materiality decisions.
if all(field in official for field in ('pres2020_D','pres2020_R')):
    screen=pd.DataFrame(records)
    comparison=screen[screen.source=='vest'].pivot(index='county',columns='candidate',values='certified_minus_raw').mul(-1)
    comparison.columns=['excess_'+candidate.lower() for candidate in comparison.columns]
    comparison['any_candidate_excess']=comparison.gt(0).any(axis=1)
    comparison['in_documented_ten']=comparison.index.isin(excluded_counties) if membership else None
    comparison['documentation_comparison']='awaiting pinned VEST county documentation'
    if membership:
        comparison['documentation_comparison']=np.select(
            [comparison.any_candidate_excess & comparison.in_documented_ten,
             comparison.any_candidate_excess,comparison.in_documented_ten],
            ['excess in documented county','excess outside documented ten','documented county without candidate excess'],
            default='no excess outside documented ten')
    comparison.to_csv(p/'vest-certified-excess-by-county.csv')
