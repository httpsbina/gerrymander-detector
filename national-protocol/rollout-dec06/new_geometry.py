from pathlib import Path
from zipfile import ZipFile
import pandas as pd,numpy as np,geopandas as gpd,shapely,json,sys
R=Path(__file__).resolve().parent
N=R.parent
def geometry(state):
 p=R/state;fips={'RI':'44','AL':'01'}[state]
 cfg={'RI':['RI2022'],'AL':['Livingston2023','Court2023']}[state]
 pts=pd.read_csv(p/'residents.csv.gz',dtype={'block':str}).set_index('block')
 points=gpd.GeoDataFrame(pts,geometry=gpd.points_from_xy(pts.lon,pts.lat),crs=4269)
 with ZipFile(next(p.glob('BlockAssign*.zip'))) as z:
  vt=pd.read_csv(z.open(next(n for n in z.namelist() if n.endswith('_VTD.txt'))),sep='|',dtype=str).set_index('BLOCKID').DISTRICT
 with ZipFile(R/'cd119.zip') as z:
  chunks=pd.read_csv(z.open('01_AL_CD119.txt' if state=='AL' else 'NationalCD119.txt'),dtype=str,chunksize=300000)
  cd=pd.concat([s[s.GEOID.str.startswith(fips)] for s in chunks]).set_index('GEOID').CDFP
 assert set(cd.index)==set(pts.index)
 points[cfg[-1]]=cd.astype(int)
 if state=='AL':
  for field in ['current','prior']:
   d=gpd.read_file(p/(field+'.geojson')).to_crs(points.crs)
   join=gpd.sjoin(points[['geometry']],d[['DISTRICT','geometry']],how='left',predicate='within')
   assert join.index.is_unique
   dif=join.DISTRICT.isna()
   print(state,field,'missing join',sum(dif),'population',pts.loc[dif,'population'].sum(),flush=True)
   if dif.any():raise ValueError('Missing polygon matches')
   labels=join.DISTRICT.astype(int)
   pop=points.population.groupby(labels).sum().sort_index()
   target=d.set_index(d.DISTRICT.astype(int)).POPULATION.sort_index()
   print(field,'official population difference',(pop-target).to_dict(),flush=True)
   if (pop!=target).any():raise ValueError('Published district populations differ from block assignment')
   if field=='current':points[cfg[0]]=labels
   elif not labels.eq(points[cfg[-1]]).all():raise ValueError('Prior polygon and Census block assignment mismatch')
 points['county']=points.index.str[:5]
 points['vtd']=vt
 assert points.vtd.notna().all()
 points['group']=points[['county','vtd',*cfg]].astype(str).agg('|'.join,axis=1)
 shape=gpd.read_file(N/'pilot-inputs/controls'/f'tl_2024_{fips}_tabblock20.zip',columns=['GEOID20']).set_index('GEOID20')
 assert set(shape.index)==set(points.index)
 units=[]
 mapping=pd.Series(index=points.index,dtype=str)
 for key,g in shape.groupby(points.group):
  merged=shapely.coverage_union_all(g.geometry.array)
  if not merged.is_valid:merged=shapely.union_all(g.geometry.array)
  components=list(shapely.get_parts(merged))
  parts=shapely.STRtree(components)
  ix,part=parts.query(g.geometry.representative_point().array,predicate='within')
  assert len(set(ix))==len(g)==len(ix)
  if len(components)>1:
   complete=shapely.covered_by(g.geometry.array[ix],np.asarray(components)[part])
   if not complete.all():raise ValueError(f'{key}: source block spans disconnected parts')
  for n,poly in enumerate(components):
   ids=g.index[ix[part==n]]
   uid=f'{key}|{n}';mapping.loc[ids]=uid
   rec=points.loc[ids[0],['county',*cfg]].to_dict()
   units.append(dict(**rec,unit_id=uid,population=int(points.loc[ids,'population'].sum()),geometry=poly))
 assert mapping.notna().all()
 mapping.rename('unit_id').to_csv(p/'block_units.csv.gz')
 gpd.GeoDataFrame(units,crs=shape.crs).to_file(p/'unit_source.gpkg',layer='units')
 print(state,len(units),'units',flush=True)
if __name__=='__main__':
 for state in sys.argv[1:]:
  try:geometry(state)
  except Exception as e:print(state,type(e).__name__,str(e),flush=True)
