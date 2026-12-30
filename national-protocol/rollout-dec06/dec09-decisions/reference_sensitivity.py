"""Compare explicit Census ZZ with nearest defined unit, without editing any map."""
import csv
import gzip
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely

out = Path(__file__).resolve().parent
for state, expected in [('NH', 3), ('IL', 72), ('CT', 81)]:
    root = out.parent / 'county-controls' / 'bundles' / state
    units = gpd.read_file(root / 'units.gpkg', layer='units').set_index('unit_id').sort_index()
    west, south, east, north = units.to_crs(4326).total_bounds
    units = units.to_crs(f'+proj=laea +lat_0={(south+north)/2} +lon_0={(west+east)/2} +datum=WGS84 +units=m')
    defined = units.loc[units.cd120 != 'ZZ']
    omitted = units.loc[units.cd120 == 'ZZ']
    tree = shapely.STRtree(defined.geometry.values)
    alternate = units.cd120.copy()
    for uid, geom in omitted.geometry.items():
        near = defined.iloc[tree.query_nearest(geom)]
        best = min(near.index, key=lambda i: (-geom.boundary.intersection(near.geometry[i].boundary).length, i))
        alternate[uid] = defined.cd120[best]
    evidence = []
    with gzip.open(root / 'block_votes.csv.gz', 'rt') as stream:
        for row in csv.DictReader(stream):
            if row['unit_id'] in omitted.index:
                assert all(float(row[k]) == 0 for k in ['population','pres2020_D','pres2020_R','pres2024_D','pres2024_R'])
                evidence.append((row['block'], row['unit_id'], 'ZZ', 'UNASSIGNED', alternate[row['unit_id']]))
    assert len({r[0] for r in evidence}) == len(evidence) == expected
    assert set(omitted.index) == {r[1] for r in evidence}
    with (out / f'{state}-reference-labels.csv').open('w') as f:
        cw = csv.writer(f)
        cw.writerow(['block','unit_id','source_label','reference_label','sensitivity_district'])
        cw.writerows(evidence)
    scores = {}
    for name, labels in [('as_drawn', units.cd120), ('nearest_defined', alternate)]:
        districts = [shapely.union_all(units.geometry[labels == d].values) for d in sorted(defined.cd120.unique())]
        scores[name] = np.mean([4*np.pi*g.area/g.length**2 for g in districts])
    scores['change'] = scores['nearest_defined'] - scores['as_drawn']
    scores['other_eleven_score_differences'] = 0
    scores['basis'] = 'Identical district vote sums and positive-mass point assignments, including the fixed silhouette sample. Only district areas and perimeters can change.'
    (out/f'{state}-sensitivity.json').write_text(json.dumps(scores, indent=2)+'\n')
