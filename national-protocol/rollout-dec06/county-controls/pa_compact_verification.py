"""Locate differences between the additive boundary tables and GEOS district unions."""
import sys
from pathlib import Path
from types import SimpleNamespace
import geopandas as gp,numpy as np,shapely
from enacted_repair import projected
p=Path(__file__).resolve().parent
sys.path.insert(0,str(p.parent/'population-release'))
from perimeters import DistrictShapes
from compact_runtime import Compact
src=next((p/'block-repair-bundles').glob('*/PA'))
u=gp.read_file(src/'units.gpkg').set_index('unit_id').sort_index()
g=projected(u).geometry.to_numpy()
c=Compact(p/'mmap-bundles/PA/bundle')
x=next(iter(c.refs.values())); orig=DistrictShapes(g)
for j in range(c.k):
    z=shapely.union_all(g[x==j]);v=4*np.pi*z.area/z.length**2
    a=c._shapes.compactness(x,j);b=orig.compactness(x,j)
    if max(abs(a-v),abs(b-v))>1e-12:print(j,a-v,b-v,flush=True)
print('overlap components',len(orig.groups),sorted(map(len,orig.groups.values()))[-15:],flush=True)
