from pathlib import Path
import geopandas as gp,shapely as sh,pandas as pd,json
R=Path(__file__).resolve().parent
for s in ('AL','RI'):
 u=gp.read_file(R.parent/'pilot-data'/s/'units.gpkg').set_index('unit_id').to_crs(4269)
 if s=='RI':
  lines=gp.read_file(next((R/s).glob('*edges.zip')),where="MTFCC = 'S1820' OR MTFCC = 'S1800' OR FULLNAME LIKE '%Ferry%'")
  print(lines.groupby(['MTFCC','FULLNAME'],dropna=False).size())
  print(lines[['FULLNAME','MTFCC','TNIDF','TNIDT']].head(8))
 else:
  island='01071|000015|5|5|1';main=island[:-1]+'0'
  a,b=u.loc[[island,main]].geometry;point=a.intersection(b)
  print(s,'touch',point.wkt[:300])
  edgefiles=list((R/s).glob('*edges.zip'))
  for f in edgefiles:
   lines=gp.read_file(f,bbox=point.buffer(.002).bounds)
   for row in lines.itertuples():
    if row.MTFCC.startswith('S') and row.geometry.distance(point)<.001:
     print(row.MTFCC,row.FULLNAME,row.geometry.distance(point),row.geometry.intersection(a).length,row.geometry.intersection(b).length)
