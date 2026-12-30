"""Resolve the unassigned San Juan block against its Census roster and the county returns."""
from pathlib import Path
import json,sys,zipfile
import pandas as pd
here=Path(__file__).resolve().parent;r=here.parent
sys.path.insert(0,str(r/'rdh-website'))
from report_gate import read_archive,digest
code='530559601032045'
county=code[:5]
dest=here/'bundles/WA'
roster=pd.read_csv(dest/'resident_blocks.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True)
unit=pd.read_csv(dest/'block_units.csv.gz',dtype=str).set_index('block',verify_integrity=True)
official=pd.read_csv(dest/'county_returns.csv',dtype={'county':str}).set_index('county')
votes=roster[['population']].copy()
votes['county']=votes.index.str[:5];votes['unit_id']=unit.unit_id.reindex(votes.index)
ledger={}
for year,fields in [('2020',['G20PREDBID','G20PRERTRU']),('2024',['G24PREDHAR','G24PRERTRU'])]:
    archive=next((r/'rdh-website/WA').glob(f'wa_{year}_*.zip'))
    frame=read_archive(archive,year).set_index('GEOID20',verify_integrity=True)
    assert not len(frame.index.difference(roster.index))
    frame=frame.reindex(roster.index).apply(pd.to_numeric,errors='raise')
    empty=roster.population.eq(0);frame.loc[empty]=frame.loc[empty].fillna(0)
    if year=='2024':
        assert list(frame[frame.isna().any(axis=1)].index)==[code] and frame.loc[code].isna().all()
        with zipfile.ZipFile(archive) as z,z.open(next(k for k in z.namelist() if k.lower().endswith('.csv'))) as f:
            records=pd.read_csv(f,dtype={'GEOID20':str},usecols=['GEOID20','PRECINCTID','COUNTYFP','VAP_MOD','G24TBALCST','G24TREGVOT'])
        row=records.set_index('GEOID20').loc[code]
        assert pd.isna(row.PRECINCTID) and row.VAP_MOD==0 and int(row.COUNTYFP)==55 and roster.at[code,'population']==1
        for field,party in zip(fields,['D','R']):
            target=int(official.at[county,'pres2024_'+party])
            known=frame.loc[frame.index.str.startswith(county),field].sum()
            residual=float(target-known)
            ledger[party]=dict(official=target,allocated_elsewhere_in_county=float(known),county_residual=residual,raw_block_votes=None,modeled_block_allocation=0)
        (here/'WA-block-review.json').write_text(json.dumps(dict(block=code,county=county,population=1,modified_voting_age_population=0,precinct=None,unit=unit.at[code,'unit_id'],votes=ledger,methodology='RDH WA README: an unassigned block with VAP_MOD zero receives no precinct allocation.',archive_sha256=digest(archive)),indent=2))
        assert all(abs(v['county_residual'])<=100 or abs(v['county_residual'])<=v['official']*.01 for v in ledger.values())
        frame.loc[code,fields]=0
    assert not frame.isna().any().any()
    for field,party in zip(fields,['D','R']):votes[f'pres{year}_{party}']=frame[field]
assert votes.unit_id.notna().all()
path=dest/'block_votes.csv.gz';votes.to_csv(path,index_label='block',compression={'method':'gzip','mtime':0})
ctrl=json.loads((dest/'controls.json').read_text());ctrl['files'][path.name]=digest(path)
ctrl['sources']['block_votes']=dict(file=path.name,url=json.loads(archive.with_name(archive.name+'.receipt.json').read_text())['url'])
review=dest/'WA-block-review.json';review.write_bytes((here/review.name).read_bytes());ctrl['files'][review.name]=digest(review)
(dest/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
