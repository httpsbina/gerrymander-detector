"""Summarize the upstream 2020 source without using it as a certified control."""
import json
import pandas as pd
import pyogrio
from acquire import ROOT
for arc in sorted(ROOT.glob('??/vest2020.zip')):
    folder=arc.parent
    fields=['G20PREDBID','G20PRERTRU']
    names=list(pyogrio.read_info(arc)['fields'])
    if not all(f in names for f in fields):
        (folder/'vest-precinct-screen.json').write_text(json.dumps({'unavailable':fields,'fields':names}))
        continue
    geo=next((k for k in ('COUNTYFP','COUNTYFP20','COUNTYFP10','COUNTYFIPS') if k in names),None)
    data=pyogrio.read_dataframe(arc,columns=fields+([geo] if geo else []),read_geometry=False)
    target=json.loads((folder/'fec.json').read_text())['certified_votes']
    if geo:
        data.groupby(geo,dropna=False)[fields].sum(min_count=1).to_csv(folder/'vest-precinct-counties.csv')
    note={'rows':len(data),'county_field':geo,'missing_values':data[fields].isna().sum().to_dict(),
          'vest_minus_fec':{f:float(data[f].sum()-target[k]) for f,k in zip(fields,['pres2020_D','pres2020_R'])},
          'raw':json.loads(arc.with_name(arc.name+'.receipt.json').read_text())}
    (folder/'vest-precinct-screen.json').write_text(json.dumps(note,indent=2))
