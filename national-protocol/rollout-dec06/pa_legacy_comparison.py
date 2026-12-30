"""Re-score archived 2024 PA assignments for the Carter comparison."""
import hashlib
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd

OUT=Path(__file__).resolve().parent
PA=OUT.parent.parent/'pennsylvania-pilot-20261201'
sys.path.insert(0,str(PA))
from freeze_paired import paired_draws
from audit_wave import DATA, sha, diagnostics, rank_summary

end=45000
path=PA/'campaign/diagnostics/00045000.json'
audit=json.loads(path.read_text())
assert sha(path)==json.loads((PA/'campaign/december-cutoff-report.json').read_text())['audit_sha256']
assert sha(DATA)==audit['dataset_sha256']
pins={key:audit[key] for key in ('dataset_sha256','runner_sha256')}
cache=hashlib.sha256(json.dumps({**audit['measurement_sources'],**pins},sort_keys=True).encode()).hexdigest()
draws=paired_draws(end,PA/'campaign/scored'/cache)
assert len(draws)==3560 and draws.seed.nunique()==8
rows=[]
for result in audit['rows']:
    metric,cohort=result['metric'],result['cohort']
    if 'carter_rank' not in result:
        continue
    selection=draws if cohort=='pooled' else draws[draws.cohort==cohort]
    matrix=np.stack([g[metric].to_numpy() for _,g in selection.groupby('seed')])
    values=diagnostics(matrix)
    for stat in ('rank_split_rhat','bulk_ess','tail_ess'):
        np.testing.assert_allclose(values[stat],result[stat],rtol=1e-12,atol=1e-12)
    mid=matrix.shape[1]//2
    for name,m in [('full',matrix),('first half',matrix[:,:mid]),('second half',matrix[:,mid:])]:
        rank=rank_summary(m,audit['carter_scores'][metric])
        if name=='full':
            for field in ('below','tied','above'):
                assert rank[field]==result['carter_rank'][field]
        rows.append(dict(cohort=cohort,metric=metric,window=name,draws=m.size,**rank))
pd.DataFrame(rows).to_csv(OUT/'PA/legacy-45000-comparison.csv',index=False)
