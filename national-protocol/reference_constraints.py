"""Reproduce both tier thresholds from projected reference plans, without vote inputs."""
import csv
import geopandas as gpd
import pandas as pd
from campaign import read
from protocol import HERE,Inputs,digest

def rows(state):
    root=HERE/'pilot-data'/state
    cfg=read(HERE/'states'/f'{state}.json');ctl=read(root/'controls.json')
    path=root/cfg['units']
    if digest(path)!=ctl['files'][path.name]:raise ValueError('Reference units hash mismatch')
    u=gpd.read_file(path,layer='units').set_index('unit_id',verify_integrity=True).sort_index()
    w,s,e,n=u.to_crs(4326).total_bounds
    data=Inputs.__new__(Inputs)
    data.geometry=u.to_crs(f'+proj=laea +lat_0={(s+n)/2} +lon_0={(w+e)/2} +datum=WGS84 +units=m').geometry.to_numpy()
    data.k=cfg['district_count'];data.pop=u.population.to_numpy();data.counties=u[cfg['county_column']].to_numpy()
    for ref in ctl['reference_plans_current_first']:
        labels=pd.factorize(u[ref],sort=True)[0]
        yield dict(state=state,reference=ref,mean_polsby_popper=data.pp(labels),split_counties=data.splits(labels),units_sha256=ctl['files'][path.name])

if __name__=='__main__':
    result=[r for s in ['RI','NC','AL','TX','PA'] for r in rows(s)]
    dest=HERE/'rollout-dec06/reference-constraints.csv'
    with dest.open('w') as f:
        w=csv.DictWriter(f,fieldnames=result[0]);w.writeheader();w.writerows(result)
