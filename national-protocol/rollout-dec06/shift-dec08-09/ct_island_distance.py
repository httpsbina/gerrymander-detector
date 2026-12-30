"""Read-only boundary distance screen of the isolated CT district 2 unit."""
import json
from pathlib import Path
import sqlite3

from pyproj import Transformer
from shapely import from_wkb
from shapely.ops import transform

here=Path(__file__).resolve().parent
p=here.parent/'county-controls/bundles/CT/units.gpkg'
project=Transformer.from_crs(4269,26918,always_xy=True).transform
def shape(blob):
    flag=(blob[3] >> 1) & 7
    return transform(project,from_wkb(blob[8+[0,32,48,48,64][flag]:]))
uid='09009|09-052|02|090091941022014'
with sqlite3.connect(f'file:{p}?mode=ro',uri=True) as db:
    island=shape(db.execute('select geom from units where unit_id=?',(uid,)).fetchone()[0])
    rows=[]
    for key,cd,g in db.execute("select unit_id,cd120,geom from units where unit_id<>? and cd120<>'ZZ'",(uid,)):
        geom=shape(g)
        rows.append(dict(unit=key,district=cd,distance_m=island.distance(geom),touches=island.touches(geom)))
nearest=sorted(rows,key=lambda r:r['distance_m'])
result={'source_unit':uid,'crs':'EPSG:26918','touching_defined_units':[r for r in rows if r['touches']],'nearest_defined':nearest[0],'nearest_within_county':next(r for r in nearest if r['unit'][:5]==uid[:5]),'nearest_within_district':next(r for r in nearest if r['district']=='02')}
(here/'CT-isolated-distance.json').write_text(json.dumps(result,indent=2)+'\n')
print(result)
