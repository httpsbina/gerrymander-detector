"""Apply the documented year-round Garden Key–Key West connection in report mode."""
import json,sys,hashlib,os
from pathlib import Path
import geopandas as gp
import pandas as pd
from shapely.geometry import Point
r=Path(__file__).resolve().parent
bundle=r/'whole-block-bundles/FL'
ferry=r/'ferry-audit'
release=r/'population-release'
sys.path.insert(0,str(release))
from gate_checks import inspect
from protocol import digest
cfg=json.loads((release/'states/FL.json').read_text())
ctrl=json.loads((bundle/'controls.json').read_text())
u=gp.read_file(bundle/'units.gpkg').set_index('unit_id',verify_integrity=True)
sources={}
for file in ['operators.csv','terminals.csv','segments.csv','operator-segments.csv']:
    receipt=json.loads((ferry/(file+'.receipt.json')).read_text())
    assert digest(ferry/file)==receipt['sha256']
    sources[file]=receipt
terms=pd.read_csv(ferry/'terminals.csv').set_index('terminal_id')
seg=pd.read_csv(ferry/'operator-segments.csv')
row=seg[(seg.segment_id==739)&(seg.operator_id==227)].iloc[0]
assert row.segment_season_start=='1-Jan' and row.segment_season_end=='31-Dec' and row.passengers>0
service=pd.read_csv(ferry/'segments.csv').set_index('segment_id').loc[739]
endpoints=[]
for terminal in [int(service.seg_terminal1_id),int(service.seg_terminal2_id)]:
    place=terms.loc[terminal]
    point=gp.GeoSeries([Point(place.longitude,place.latitude)],crs=4326).to_crs(u.crs).iloc[0]
    found=u.index[u.sindex.query(point,predicate='intersects')].tolist()
    assert len(found)==1,found
    endpoints.append(found[0])
record=dict(segment=739,return_segment=1008,operator=227,season=['1-Jan','31-Dec'],reported_trips=int(row.trips_per_year),endpoints=endpoints,sources=sources)
file=bundle/'fl-ferry.json'
file.write_text(json.dumps(record,indent=2)+'\n')
cfg['manual_edges']=[dict(left=endpoints[0],right=endpoints[1],evidence='fl-ferry.json')]
ctrl['verified_manual_edges']=cfg['manual_edges']
ctrl['files'][file.name]=digest(file)
(bundle/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
(bundle/'report-state-config.json').write_text(json.dumps(cfg,indent=2)+'\n')
(bundle/'report.json').write_text(json.dumps(inspect(cfg,bundle),indent=2)+'\n')
print(endpoints)
