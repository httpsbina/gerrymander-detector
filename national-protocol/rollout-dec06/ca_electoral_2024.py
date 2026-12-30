"""Build California 2024 with the merged 1.0.4 precinct placement rule. Run with the pinned science Python."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
CA = ROOT / 'CA'
OUT = CA / 'electoral-104'
sys.path.insert(0, str(ROOT/'surcharge-selection/release-src'))
from protocol import P, digest
from vote_reconciliation import reconcile

fields = ['pres2024_D', 'pres2024_R']
major = ['PRSDEM01','PRSREP01']
tol = P['vote_gate']['absolute_votes']


from documented_placement import place, county_only

def main():
    OUT.mkdir(exist_ok=True)
    report = json.loads((CA/'swd-2024-county-gate.json').read_text())
    for name,pin in report['inputs'].items():
        assert digest(CA/name)==pin
    files = ['state_g24_sov_data_by_g24_srprec.zip','state_g24_sr_blk_map.csv','state_g24_voters_by_block20.zip']
    sources={}
    for name in files:
        rec=json.loads((CA/(name+'.receipt.json')).read_text())
        assert digest(CA/name)==rec['sha256']
        sources[name]=rec
    votes=pd.read_csv(CA/files[0],dtype=str).set_index('SRPREC_KEY',verify_integrity=True)
    cross=pd.read_csv(CA/files[1],usecols=['BLOCK_KEY','SRPREC_KEY','PCTSRPREC'],dtype={'BLOCK_KEY':str,'SRPREC_KEY':str})
    x=cross.loc[cross.PCTSRPREC>0].copy()
    total=x.groupby('SRPREC_KEY').PCTSRPREC.transform('sum')
    assert np.allclose(total,100,rtol=0,atol=1e-5)
    weights=x.PCTSRPREC/total
    t=pd.read_csv(CA/files[2],usecols=['BLOCK20','TOTREG_R'],dtype={'BLOCK20':str}).set_index('BLOCK20',verify_integrity=True).TOTREG_R
    pop=pd.read_csv(CA/'residents.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True).population
    returns=pd.read_csv(CA/'county-canvasses.csv',dtype={'county':str}).set_index('county',verify_integrity=True)
    assert x.SRPREC_KEY.isin(votes.index).all() and x.BLOCK_KEY.isin(pop.index).all()
    known=pd.DataFrame(index=pop.index)
    for col in votes.filter(regex='^PRS').columns:
        counts=x.SRPREC_KEY.map(pd.to_numeric(votes[col],errors='coerce'))
        known[col]=(counts*weights).groupby(x.BLOCK_KEY).sum().reindex(pop.index,fill_value=0.)
    raw=pd.read_csv(CA/'swd-2024-provisional-block-contributions.csv.gz',dtype={'block':str}).set_index('block')
    inc=pop.gt(0)&pop.index.isin(x.BLOCK_KEY)&raw.PRSDEM01_incomplete.reindex(pop.index)
    assert (raw.PRSDEM01_incomplete==raw.PRSREP01_incomplete).all() and inc.sum()==2418
    turnout=t.reindex(pop.index)
    assert turnout[inc].notna().all()
    before=known.sum(axis=1)
    room=(turnout-before).clip(lower=0).fillna(0)
    two=known[major].sum(axis=1)
    over=inc & (two>turnout+tol)
    assert over.sum()==207
    ledger=pd.DataFrame(dict(county=pop.index.str[:5],population=pop,incomplete=inc,turnout=turnout,
                             known_two_party=two,known_all_reported_candidates=before,available=room))
    for field,col in zip(fields,major):
        ledger['known_'+field]=known[col]
    ledger['source']='SWDB G24 SR precinct candidate counts and official precinct-to-block conversion'
    ledger.loc[over].to_csv(OUT/'official-conversion-207.csv',index_label='block')
    screen = pd.read_csv(CA/'swd-2024-county-screen.csv',dtype={'county':str})
    summary=[]
    for code,indices in ledger.groupby('county').groups.items():
        loc=ledger.loc[indices]
        kk=known.loc[indices,major].to_numpy()
        capacity=loc.available.to_numpy()
        selected=loc.incomplete.to_numpy()
        certified=returns.loc[code,fields].to_numpy(dtype=float)
        residual=np.rint(certified-kk.sum(axis=0))
        np.testing.assert_allclose(kk.sum(axis=0)+residual,certified,rtol=0,atol=tol)
        assert (residual>=0).all()
        available=capacity[selected].sum()
        src = screen.loc[screen.county.eq(code)].set_index('candidate').loc[major]
        offmap = src.known_without_conversion.to_numpy(dtype=float)
        masked = src.gap_before_allocation.to_numpy(dtype=float)
        np.testing.assert_allclose(masked+offmap,residual)
        # The known off-crosswalk source votes are small ordinary conversion
        # gaps. Screen them separately; they do not belong to masked blocks.
        if np.any((offmap>P['vote_gate']['county_votes']) & (offmap>certified*P['vote_gate']['county_fraction'])):
            raise ValueError('Unreviewed material off-crosswalk count')
        primary,fallback=place(kk,loc.turnout.to_numpy(),loc.known_all_reported_candidates.to_numpy(),selected,masked)
        remaining_capacity=np.maximum(0.,capacity-primary.sum(axis=1)-fallback.sum(axis=1))
        ordinary=county_only(remaining_capacity,kk,offmap)
        for j,field in enumerate(fields):
            ledger.loc[indices,'ordinary_'+field]=ordinary[:,j]
        for j,field in enumerate(fields):
            ledger.loc[indices,'turnout_'+field]=primary[:,j]
            ledger.loc[indices,'rule2_'+field]=fallback[:,j]
            bound=min(available,residual[j])
            summary.append(dict(county=code,name=returns.at[code,'name'],field=field,residual=residual[j],
                                certified=certified[j],incomplete_blocks=selected.sum(),available=available,
                                incomplete_addition=primary[:,j].sum(),ordinary_conversion=ordinary[:,j].sum(),rule2_remainder=fallback[:,j].sum(),
                                rule1_candidate_upper=bound,upper_pct=100*bound/certified[j],
                                material=(bound>P['vote_gate']['county_votes'] and bound>certified[j]*P['vote_gate']['county_fraction'])))
    records=pd.DataFrame(summary)
    final=ledger[['population','county']].copy()
    increments=ledger[['turnout_'+f for f in fields]+['rule2_'+f for f in fields]+['ordinary_'+f for f in fields]].sum(axis=1)
    for f in fields:
        final[f]=ledger['known_'+f]+ledger['turnout_'+f]+ledger['rule2_'+f]+ledger['ordinary_'+f]
    assert (increments.loc[over]==0).all() and (increments<=room+tol).all()
    after=before+increments
    new=(after>turnout+tol)&~(before>turnout+tol)
    assert not new.any() and not increments[turnout.isna()].any()
    statewide=records.groupby('field').certified.sum().astype(int).to_dict()
    verified,gate=reconcile(final,returns,statewide,P['vote_gate'],fields)
    assert not gate['flags']
    np.testing.assert_allclose(verified[fields],final[fields],atol=tol,rtol=0)
    np.testing.assert_allclose(final.groupby('county')[fields].sum(),returns.loc[sorted(returns.index),fields],atol=tol,rtol=0)
    for j,f in enumerate(fields):
        assert records.loc[records.field==f,'residual'].sum()<=statewide[f]*P['vote_gate']['state_fraction']
    final.to_csv(OUT/'2024-blocks.csv.gz',index_label='block',compression={'method':'gzip','mtime':0})
    ledger.loc[inc|increments.gt(0)].to_csv(OUT/'allocation-ledger.csv.gz',index_label='block',compression={'method':'gzip','mtime':0})
    # Split the original residual by source. Individual fallback votes have no precinct labels.
    screen = pd.read_csv(CA/'swd-2024-county-screen.csv',dtype={'county':str})
    screen['field'] = screen.candidate.map(dict(zip(major,fields)))
    records = records.merge(screen[['county','field','known_without_conversion','gap_before_allocation']],
                            on=['county','field'],validate='one_to_one')
    assert (records.residual==records.known_without_conversion+records.gap_before_allocation).all()
    records['fallback_reason'] = np.where(records.rule2_remainder<=tol,'none',
                                 np.where(records.incomplete_blocks.eq(0),'no incomplete recipients',
                                          'combined residual exceeds shared turnout headroom'))
    records.to_csv(OUT/'county-results.csv',index=False)
    result=dict(status='2024 electoral pass',merced_decision='documented precinct masking, rule 2; 475-vote geographic sensitivity retained',county_checks=len(records),county_flags=gate['flags'],
                existing_two_party_overages_in_incomplete_blocks=int(over.sum()),
                existing_all_candidate_overages_in_incomplete_blocks=int(((before>turnout+tol)&inc).sum()),
                new_overages=int(new.sum()),rule2_counties=records.loc[records.rule2_remainder>tol,'name'].unique().tolist(),
                totals=records.groupby('field')[['residual','incomplete_addition','rule2_remainder','ordinary_conversion']].sum().to_dict('index'),
                merced=records.loc[records.county=='06047'].to_dict('records'),sources=sources)
    (OUT/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print({k:v for k,v in result.items() if k!='sources'})


if __name__=='__main__':
    main()
