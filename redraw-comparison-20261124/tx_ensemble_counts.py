"""Tabulate paired 2025-map exceedances, including starting cohorts and earlier freeze."""
import json
from pathlib import Path
import pandas as pd
from hashlib import sha256

here=Path(__file__).resolve().parent
base=here/'texas-ensemble-widths'
original=pd.read_csv(base/'original-hits.csv.gz')
refined=pd.read_csv(base/'refined-hits.csv.gz')
maps=pd.read_csv(here/'historical/map_summary.csv').query("state=='tx' and map=='PLANC2333'").set_index(['swing','contest','width_pp'])
results=[]
expected={'original-70000':5560,'original-400000':31960,'baseline':5960,'compactness':9160}
ensembles={'original-70000':original[original.step<70000],'original-400000':original,**dict(tuple(refined.groupby('ensemble')))}
for label,draws in ensembles.items():
    for (swing,contest), group in draws.groupby(['swing','contest']):
        assert len(group)==expected[label] and not group.duplicated(['seed','step']).any()
        for cohort,sub in [('Pooled',group),*group.groupby('cohort')]:
            for w in (1.,1.5,2.):
                hits=int(sub[str(w)].sum())
                assert sub[str(w)].isin([0,1]).all()
                results.append(dict(ensemble=label,cohort=cohort,swing=swing,contest=contest,width=w,
                                    enacted=int(maps.at[(swing,contest,w),'continuous_gain']),
                                    hits=hits,draws=len(sub)))
counts=pd.DataFrame(results)
for cohort in ('baseline','compactness'):
    end=75000 if cohort=='baseline' else 115000
    folder=here.parent/f'refined-ensemble-20261125/{cohort}_ranks_{end}'
    assert sha256((folder/'ranks.csv').read_bytes()).hexdigest()==json.loads((folder/'provenance.json').read_text())['rank_table_sha256']
    ranks=pd.read_csv(folder/'ranks.csv').query("metric=='continuous_maximum_1_5' and map=='PLANC2333'")
    for r in ranks.itertuples():
        row=counts.loc[(counts.ensemble==cohort)&(counts.cohort==r.cohort)&(counts.swing=='proportional')&(counts.contest==r.contest)&(counts.width==1.5)].iloc[0]
        assert row.hits==r.tied+r.above and row.draws==r.draws
previous=pd.read_csv(here.parent/'continuous-log-odds-20261126/results/continuous_log_odds_comparison.csv').query("state=='tx'")
for r in previous.itertuples():
    row=counts.loc[(counts.ensemble=='original-400000')&(counts.cohort==r.cohort)&(counts.swing=='log_odds')&(counts.contest==r.contest)&(counts.width==1.5)].iloc[0]
    assert row.hits==r.matching_or_exceeding and row.draws==r.draws
counts.to_csv(base/'counts.csv',index=False)
print(counts.query("cohort=='Pooled'").pivot(index=['contest','swing','width'],columns='ensemble',values='hits'))
