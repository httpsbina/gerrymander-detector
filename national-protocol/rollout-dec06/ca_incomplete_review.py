"""Bound missing presidential contributions and evaluate a review-only allocation."""
from pathlib import Path
import hashlib
import json
import sys

import numpy as np
import pandas as pd

root = Path(__file__).resolve().parent
folder = root / 'CA'
out = folder / 'population-allocation-review'
out.mkdir(exist_ok=True)
sys.path.insert(0, str(root/'surcharge-selection/release-src'))
from protocol import P, digest
from vote_reconciliation import reconcile

policy = P['vote_gate']
county = pd.read_csv(folder/'county-canvasses.csv',dtype={'county':str}).set_index('county',verify_integrity=True)
population = pd.read_csv(folder/'residents.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True).population
src = 'state_g24_sov_data_by_g24_srprec.zip'
cross = 'state_g24_sr_blk_map.csv'
turnout_src = 'state_g24_voters_by_block20.zip'
turnout = pd.read_csv(folder/turnout_src,usecols=['BLOCK20','TOTREG_R'],dtype={'BLOCK20':str}).set_index('BLOCK20',verify_integrity=True).TOTREG_R
receipts = {}
for filename in (src,cross,turnout_src):
    receipt=json.loads((folder/(filename+'.receipt.json')).read_text())
    assert digest(folder/filename)==receipt['sha256']
    receipts[filename]=receipt
previous=json.loads((folder/'swd-2024-county-gate.json').read_text())
for filename,sha in previous['inputs'].items():
    assert digest(folder/filename)==sha
prec=pd.read_csv(folder/src,dtype=str).set_index('SRPREC_KEY',verify_integrity=True)
x=pd.read_csv(folder/cross,usecols=['BLOCK_KEY','SRPREC_KEY','PCTSRPREC'],dtype={'BLOCK_KEY':str,'SRPREC_KEY':str})
x=x[x.PCTSRPREC>0].copy()
assert x.SRPREC_KEY.isin(prec.index).all() and x.BLOCK_KEY.isin(population.index).all()
shares=x.groupby('SRPREC_KEY').PCTSRPREC.transform('sum')
assert np.allclose(shares,100,rtol=0,atol=1e-5)
# Remove published percentage rounding so every mapped, reported precinct total is conserved.
x['weight']=x.PCTSRPREC/shares
mapped=pd.Index(x.SRPREC_KEY.unique())
raw=pd.read_csv(folder/'swd-2024-provisional-block-contributions.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True)
base=pd.DataFrame({'population':population,'county':population.index.str[:5]})
details=[]
ledgers=[]
fields=['pres2024_D','pres2024_R']
marks=[]
for field,col in zip(fields,['PRSDEM01','PRSREP01']):
    val=pd.to_numeric(prec[col],errors='coerce')
    v=x.SRPREC_KEY.map(val)
    missing=v.isna()
    typ=missing.groupby(x.BLOCK_KEY).agg(['any','all'])
    selected=typ.index[typ['any'] & population.loc[typ.index].gt(0)]
    assert len(selected)==2418
    marks.append(selected)
    strata=pd.Series(np.where(typ.loc[selected,'all'],'wholly missing','partial'),index=selected)
    known=(v*x.weight).groupby(x.BLOCK_KEY).sum(min_count=1).reindex(base.index)
    # The separate 1.0.4 evidence ledger must cover every unconverted populated block.
    zero=pd.read_csv(folder/'swd-2024-registration-zero-ledger-104.csv.gz',dtype={'block':str}).set_index('block')
    assert set(population.index[population.gt(0)&~population.index.isin(typ.index)])==set(zero.index)
    base[field]=known.fillna(0)
    target_share=x.loc[x.BLOCK_KEY.isin(selected)&missing].groupby('SRPREC_KEY').weight.sum()
    for code,group in prec.groupby('FIPS'):
        candidate=val.loc[group.index]
        total=int(county.at[code,field])
        reported=int(candidate.sum())
        offmap=int(candidate.loc[~candidate.index.isin(mapped)].sum())
        unreported=total-reported
        residual=unreported+offmap
        assert unreported>=0
        targets=selected[selected.str.startswith(code)]
        pop=population.loc[targets]
        # Under certified residual accounting, moving all unconverted candidate votes is
        # a safe ceiling. Also bound masked precincts using turnout and crosswalk support.
        unknown=group.loc[candidate.isna()]
        caps=pd.to_numeric(unknown.TOTVOTE,errors='coerce')
        weights=target_share.reindex(caps.index,fill_value=0).sort_values(ascending=False)
        capacity=caps.reindex(weights.index).fillna(unreported).clip(upper=unreported)
        available=(unreported-capacity.cumsum().shift(fill_value=0)).clip(lower=0)
        masked_bound=float((np.minimum(available,capacity)*weights).sum())
        # Unknown source discrepancies cannot be localized using recorded precinct turnout.
        remainder=max(0,unreported-int(capacity.sum()))
        conservative=residual if len(targets) else 0
        tighter=min(conservative,masked_bound+offmap+remainder) if len(targets) else 0
        material=lambda gap: gap>policy['county_votes'] and gap>total*policy['county_fraction']
        loc=base.county.eq(code)
        np.testing.assert_allclose(base.loc[loc,field].sum(),total-residual,rtol=0,atol=policy['absolute_votes'])
        delta=pop/pop.sum()*residual if len(targets) else pd.Series(dtype=float)
        if len(targets):
            base.loc[targets,field]+=delta
            ledgers.append(pd.DataFrame({'county':code,'block':targets,'field':field,'type':strata.loc[targets],
                'population':pop,'published_known':raw.loc[targets,col+'_known_contribution'],
                'normalized_known':known.loc[targets],'population_addition':delta,'modeled':base.loc[targets,field]}).reset_index(drop=True))
        details.append(dict(county=code,name=county.at[code,'name'],field=field,certified=total,
            incomplete=len(targets),wholly_missing=int(strata.loc[targets].eq('wholly missing').sum()),partial=int(strata.loc[targets].eq('partial').sum()),
            population=int(pop.sum()),wholly_missing_population=int(pop[strata.loc[targets].eq('wholly missing')].sum()),
            masked_or_other_source_gap=unreported,known_offmap=offmap,county_residual=residual,conservative_upper=conservative,
            masked_precinct_upper=masked_bound,unexplained_over_turnout_capacity=remainder,geography_upper=tighter,
            upper_pct=100*tighter/total,above_threshold=material(tighter),draft_allocated=float(delta.sum())))
assert marks[0].equals(marks[1])
rows=pd.DataFrame(details)
ledger=pd.concat(ledgers,ignore_index=True)
ctl={field:int(county[field].sum()) for field in fields}
adjusted,report=reconcile(base,county,ctl,policy,fields)
assert not report['flags'],report['flags']
for field in fields:
    raw_change=rows.loc[rows.field.eq(field),'county_residual'].sum()
    assert raw_change<=ctl[field]*policy['state_fraction']
    np.testing.assert_allclose(adjusted[field].groupby(base.county).sum().loc[county.index],county[field],atol=policy['absolute_votes'],rtol=0)
    # In recipient counties the allocation already reconciles; other counties use rule 1.
    for r in rows.loc[rows.field.eq(field)&rows.incomplete.eq(0)].itertuples():
        assert r.county_residual<=policy['county_votes'] or r.county_residual<=r.certified*policy['county_fraction']
rows.to_csv(out/'county-bounds.csv',index=False)
ledger.to_csv(out/'block-ledger.csv.gz',index=False,compression={'method':'gzip','mtime':0})
pd.DataFrame(report['factors']).to_csv(out/'gate-factors.csv',index=False)
two_party=base.loc[marks[0],fields].sum(axis=1)
recorded=turnout.reindex(marks[0])
known_two_party=ledger.groupby('block').normalized_known.sum().reindex(marks[0])
prior_excess=known_two_party.gt(recorded+1e-6)
draft_excess=two_party.gt(recorded+1e-6)
audit=dict(already_above_turnout=int(prior_excess.sum()),newly_above_turnout=int((draft_excess & ~prior_excess).sum()),missing_turnout_rows=int(recorded.isna().sum()),modeled_above_recorded_turnout=int(two_party.gt(recorded+1e-6).sum()),
           total_modeled_excess_on_reported_blocks=float((two_party-recorded).clip(lower=0).sum()))
summary=dict(protocol='prospective 1.0.4, unmerged population-allocation test',sources=receipts,
             material=rows.loc[rows.above_threshold,['name','field','certified','geography_upper','upper_pct']].to_dict('records'),
             categories=ledger.loc[ledger.field.eq(fields[0])].groupby('type').population.agg(['size','sum']).to_dict('index'),
             county_gate_flags=report['flags'],county_candidate_passes=len(rows),turnout_screen=audit,
             rounding='Normalized positive crosswalk shares to sum to one in each mapped precinct',
             statewide_candidate_residual=rows.groupby('field').county_residual.sum().to_dict())
(out/'result.json').write_text(json.dumps(summary,indent=2)+'\n')
print(summary['material'],summary['categories'],audit)
