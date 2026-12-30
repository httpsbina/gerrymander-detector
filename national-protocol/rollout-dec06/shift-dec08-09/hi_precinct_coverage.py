"""Check which Census residents fall within the contemporaneous VEST precinct geometry."""
from pathlib import Path
import json
import geopandas as gp
import pandas as pd
here=Path(__file__).resolve().parent
d=here.parent/'HI'
p=gp.read_file(d/'vest2020.zip')
assert sum(p.PRECINCT=='13-09')==1
precinct=p.loc[p.PRECINCT=='13-09'].iloc[0]
b=pd.read_csv(d/'residents.csv.gz',dtype={'block':str})
points=gp.GeoSeries(gp.points_from_xy(b.lon,b.lat),crs=4269).to_crs(p.crs)
inside=points.covered_by(precinct.geometry)
summary={}
for code in sorted(set(b.block.str[:5])):
    county=b.block.str.startswith(code)
    summary[code]=dict(residents_inside=int(b.population[county&inside].sum()),residents_outside=int(b.population[county&~inside].sum()),blocks_inside=int((county&inside).sum()))
print(summary)
(here/'HI-2020-precinct-spatial-check.json').write_text(json.dumps(dict(precinct='13-09',vest_county=str(precinct.COUNTYFP),method='2020 Census internal block points covered by 2020 VEST polygon',coverage=summary,source=json.loads((d/'vest2020.zip.receipt.json').read_text())),indent=2)+'\n')
