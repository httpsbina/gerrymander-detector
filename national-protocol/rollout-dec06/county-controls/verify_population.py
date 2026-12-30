"""Verify point weights against the block roster and compare NJ compact and full scores."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys
import numpy as np
import pandas as pd
import geopandas as gpd
here=Path(__file__).resolve().parent
release=here.parent/'population-release'
sys.path.insert(0,str(release))
from compact_runtime import build,Compact
from protocol import Inputs
root=here/'followup-bundles/NJ'
pts=gpd.read_file(root/'points.gpkg').set_index('point_id',verify_integrity=True).sort_index()
roster=pd.read_csv(root/'resident_blocks.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True).sort_index()
assert pts.index.tolist()==roster.index.tolist()
np.testing.assert_array_equal(pts.population,roster.population)
cfg=json.loads((release/'states/NJ.json').read_text())
data=Inputs(cfg,root)
with TemporaryDirectory() as tmp:
    compact_path=Path(tmp)/'NJ';build(data,compact_path);compact=Compact(compact_path)
    np.testing.assert_array_equal(compact.pop,data.pop)
    np.testing.assert_array_equal(compact.resident_pop,data.resident_pop)
    for ref,labels in data.refs.items():
        full=data.score_full(labels);fast=compact.score(labels)
        for k,v in full.items():np.testing.assert_allclose(fast[k],v,atol=1e-10,rtol=1e-10)
print(json.dumps(dict(blocks=len(pts),balance=int(data.pop.sum()),geographic_mass=int(data.mass.sum()),reference=ref,matched_statistics=len(full))))
