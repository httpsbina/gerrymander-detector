"""Independently recover the flagged merged unit directly from its two source polygons."""
from pathlib import Path
import json,hashlib,geopandas as gp,shapely
from repair_geometry import polygons
p=Path(__file__).resolve().parent
src=p.parents[2]/'pennsylvania-pilot-20261201/validated-topology'
report=json.loads((src/'report.json').read_text())
file=src/'units.gpkg'
pin=hashlib.sha256(file.read_bytes()).hexdigest()
assert pin==report['output_sha256']['units.gpkg']
ids=['091:003410:4|0','091:003420:4|0']
subset=gp.read_file(file,where="UNIQUE_ID IN ('091:003410:4|0','091:003420:4|0')")
assert sorted(subset.UNIQUE_ID)==ids
u=gp.read_file(p/'followup-bundles/PA/units.gpkg',layer='units').set_index('unit_id')
w,s,e,n=u.to_crs(4326).total_bounds
crs=f'+proj=laea +lat_0={(s+n)/2} +lon_0={(w+e)/2} +datum=WGS84 +units=m'
orig=u.to_crs(crs).geometry['+'.join(ids)]
parts=subset.to_crs(crs).geometry
fixed=polygons(shapely.union_all([polygons(shapely.make_valid(g)) for g in parts]))
delta_a=abs(fixed.area/orig.area-1)
delta_p=abs(fixed.length/orig.length-1)
result=dict(source=str(file),source_sha256=pin,units=ids,valid=bool(fixed.is_valid),
            area_change_fraction=delta_a,perimeter_change_fraction=delta_p,passes=bool(fixed.is_valid and max(delta_a,delta_p)<.001))
print(json.dumps(result,indent=2))
if result['passes']:
    gp.GeoDataFrame({'unit_id':['+'.join(ids)]},geometry=[fixed],crs=crs).to_file(p/'PA-source-reconstruction.gpkg',layer='repair')
