"""Validate raw BAF district coverage before deciding a state's modeling units."""
from zipfile import ZipFile
import json,pandas as pd
from acquire import ROOT
for folder in sorted(p for p in ROOT.glob('??') if p.is_dir()):
    roster=pd.read_csv(folder/'residents.csv.gz',usecols=['block','population'],dtype={'block':str}).set_index('block',verify_integrity=True)
    with ZipFile(next(folder.glob('BlockAssign_ST*.zip'))) as z:
        items=[n for n in z.namelist() if n.endswith('_VTD.txt')]
        row=dict(blocks=len(roster),population=int(roster.population.sum()),member=items)
        if len(items)==1:
            df=pd.read_csv(z.open(items[0]),sep='|',dtype=str).set_index('BLOCKID',verify_integrity=True)
            missing=roster.index.difference(df.DISTRICT.dropna().index)
            row.update(unlisted_blocks=len(missing),unlisted_residents=int(roster.loc[missing,'population'].sum()),extra_blocks=len(df.index.difference(roster.index)),county_vtd_pairs=len(set(zip(df.index.str[:5],df.DISTRICT))),placeholder_codes={str(k):int(v) for k,v in df.DISTRICT.value_counts().items() if k in ('ZZZZZZ','ZZ','999999')})
        (folder/'baf-screen.json').write_text(json.dumps(row,indent=2))
