"""Find the narrowest seven-tip window within the prespecified 40–60% search band."""
import csv
from fractions import Fraction
import geopandas as gpd
import numpy as np
import pandas as pd
from compact_dispatch import verified
from protocol import HERE

data,_,_=verified('NC')
u=gpd.read_file(HERE/'pilot-data/NC/units.gpkg',layer='units',ignore_geometry=True).set_index('unit_id').sort_index()
assert list(u.index)==list(data.ids)
legacy=pd.read_csv(HERE.parent/'redraw-comparison-20261124/historical/district_tipping_shares.csv',float_precision='round_trip')
rows=[]
for ref,labels in data.refs.items():
    index,names=pd.factorize(u[ref],sort=True)
    np.testing.assert_array_equal(index,labels)
    counts=[list(map(lambda v: Fraction(str(v)),data.votes['pres2024'][labels==j].sum(axis=0))) for j in range(len(names))]
    d=sum(x for x,y in counts);r=sum(y for x,y in counts);share=d/(d+r)
    tips={int(names[i]):100*(share*(x+y)/(2*x) if x>=y else 1-(1-share)*(x+y)/(2*y)) for i,(x,y) in enumerate(counts)}
    prior=legacy.query("state=='nc' and contest=='President' and swing=='proportional' and map==@ref")
    for name,table in [('legacy',dict(zip(prior.district,prior.tipping_share_pct))),('1.0.3',tips)]:
        ordered=sorted((v,k) for k,v in table.items() if 40<=v<60)
        for i in range(len(ordered)-6):
            group=ordered[i:i+7];lo,low=group[0];hi,high=group[-1]
            rows.append(dict(map=ref,method=name,districts=','.join(str(k) for v,k in group),
                first=low,last=high,first_tip_pct=float(lo),last_tip_pct=float(hi),span_pp=float(hi-lo),
                slack_pp=float(Fraction(3,2)-(hi-lo))))
out=pd.DataFrame(rows)
out.to_csv(HERE/'rollout-dec06/NC/seven-district-windows.csv',index=False)
print(out.sort_values('span_pp').groupby(['map','method'],sort=False).head(2).to_string(index=False))
