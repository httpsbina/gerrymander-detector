"""Classify the failing AL component against actual Census water before adding an edge."""
from pathlib import Path
import geopandas as gp,json,shapely
R=Path(__file__).resolve().parent
u=gp.read_file(R.parent/'pilot-data/AL/units.gpkg').set_index('unit_id').to_crs(4269)
k='01071|000015|5|5|1';a=u.loc[k].geometry
layers=list((R/'AL').glob('*_areawater.zip'))
waters=[]
for f in layers:
    w=gp.read_file(f,bbox=a.buffer(.002).bounds).to_crs(u.crs)
    waters.extend(w.geometry)
water=shapely.union_all(waters)
def metric(g):return gp.GeoSeries([g],crs=u.crs).to_crs(5070).iloc[0]
bound=metric(a).boundary
wet=metric(water)
info={'boundary_metres':bound.length,'dry_boundary_metres_outside_1m_water_buffer':bound.difference(wet.buffer(1)).length,'water_sources':[json.loads((f.with_name(f.name+'.receipt.json')).read_text()) for f in layers],'neighbors':{}}
for name,r in u[u.intersects(a)].iterrows():
    if name==k:continue
    line=metric(r.geometry).boundary.intersection(bound)
    info['neighbors'][name]=dict(shared_metres=line.length,dry_shared_metres=line.difference(wet.buffer(1)).length)
(R/'AL/water-rule.json').write_text(json.dumps(info,indent=2));print(info)
