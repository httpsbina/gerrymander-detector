"""Report PA's county calibration and the production scorer's independent geometry check."""
from pathlib import Path
import json,sys
import numpy as np
import geopandas as gpd
import shapely
here=Path(__file__).resolve().parent
release=here.parent/'population-release'
sys.path.insert(0,str(release))
from gate_checks import inspect
from protocol import reconcile_votes, digest
cfg=json.loads((release/'states/PA.json').read_text())
root=here/'followup-bundles/PA'
control=json.loads((root/'controls.json').read_text())
units=gpd.read_file(root/'units.gpkg').set_index('unit_id').sort_index()
ledger=here/'PA-monroe-block-adjustments.csv.gz'
_,votes=reconcile_votes(cfg,control,units,root,ledger)
checks=inspect(cfg,root)
w,s,e,n=units.to_crs(4326).total_bounds
projected=units.to_crs(f'+proj=laea +lat_0={(s+n)/2} +lon_0={(w+e)/2} +datum=WGS84 +units=m')
reasons=shapely.is_valid_reason(projected.geometry.array)
bad={str(unit):str(reason) for unit,reason in zip(units.index,reasons) if reason!='Valid Geometry'}
out=dict(enrollment='blocked' if bad else 'see production gate',checks=checks,documented_adjustments=votes['documented_placement'],county_flags=votes['flags'],adjustments_sha256=digest(ledger),invalid_projected_units=bad)
(here/'PA-monroe-review.json').write_text(json.dumps(out,indent=2)+'\n')
