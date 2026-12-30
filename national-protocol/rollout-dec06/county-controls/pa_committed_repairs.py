"""Combine the eleven staged repairs with the Census dissolve in the original scoring CRS."""
from enacted_repair import *
import math
root=HERE/'followup-bundles/PA'
native=gp.read_file(root/'units.gpkg').set_index('unit_id').sort_index()
points=gp.read_file(root/'points.gpkg').set_index('point_id').sort_index()
before=projected(native);after=before.copy()
accepted=gp.read_file(HERE/'PA-geometry-repair.gpkg').set_index('unit_id')
assert accepted.crs==before.crs
for uid,g in accepted.geometry.items():after.at[uid,'geometry']=g
rebuilt,source=census_unit(points,before.crs,TARGET)
after.at[TARGET,'geometry']=rebuilt
assert after.is_valid.all()
dst=HERE/'PA-census-block-dissolve.gpkg'
gp.GeoDataFrame({'unit_id':[TARGET]},geometry=[rebuilt],crs=after.crs).to_file(dst,layer='reconstructed')
def measure(frame):
    records={}
    for cd,group in frame.groupby('Carter'):
        g=shapely.union_all(group.geometry)
        records[str(cd)]=4*math.pi*g.area/g.length**2
    return records
old,new=measure(before),measure(after)
only_target=before.copy();only_target.at[TARGET,'geometry']=rebuilt
prior_only=after.copy();prior_only.at[TARGET,'geometry']=before.at[TARGET,'geometry']
single_mean=np.mean(list(measure(only_target).values()))
prior_mean=np.mean(list(measure(prior_only).values()))
oldmean=np.mean(list(old.values()));newmean=np.mean(list(new.values()))
result=dict(target_only_mean=single_mean,prior_eleven_only_mean=prior_mean,source=source,rebuilt_sha256=digest(dst),accepted_sha256=digest(HERE/'PA-geometry-repair.gpkg'),before=old,after=new,mean_before=oldmean,mean_after=newmean,change=abs(newmean/oldmean-1))
(HERE/'PA-committed-repairs-comparison.json').write_text(json.dumps(result,indent=2)+'\n')
print(oldmean,newmean,result['change'])
