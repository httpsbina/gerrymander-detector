"""Report the three in-state public ferry legs documented in the NY harbor circuit."""
import csv
import hashlib
import json
from pathlib import Path

import geopandas as gp
import networkx as nx

s = Path(__file__).resolve().parent
geo = s.parent / 'NY/overnight-geography'
src = s.parent / 'ferry-audit'
def records(name):
    p = src / name
    receipt = json.loads((src / (name + '.receipt.json')).read_bytes())
    assert hashlib.sha256(p.read_bytes()).hexdigest() == receipt['sha256']
    with p.open() as f:
        return list(csv.DictReader(f))

u = gp.read_file(geo / 'units.gpkg').set_index('unit_id').to_crs(26918)
g = nx.Graph()
g.add_nodes_from(u.index)
with (geo / 'rook.csv').open() as f:
    g.add_edges_from((r['left'], r['right']) for r in csv.DictReader(f))
ids = {}
distances = {}
for r in records('terminals.csv'):
    terminal = r['terminal_id']
    if terminal not in ('362','628','657'):
        continue
    pts = gp.points_from_xy([float(r['longitude'])], [float(r['latitude'])], crs=4326).to_crs(26918)
    nearby = u.geometry.distance(pts[0]).nsmallest(2)
    assert nearby.iloc[0] < nearby.iloc[1]
    ids[terminal] = nearby.index[0]
    distances[terminal] = nearby.to_dict()
assert ids['362'].endswith('360610001001000') and ids['628'].endswith('360610001001001')
assert ids['657'].startswith('36061')
segments = {r['segment_id']:r for r in records('segments.csv')}
legs = []
for r in records('operator-segments.csv'):
    if r['segment_id'] not in ('3078','3080','3082') or r['operator_id'] != '374':
        continue
    assert r['segment_season_start']=='1-Jan' and r['segment_season_end']=='31-Dec' and int(r['trips_per_year'])>0
    seg = segments[r['segment_id']]
    a,b = ids[seg['seg_terminal1_id']], ids[seg['seg_terminal2_id']]
    g.add_edge(a,b)
    legs.append(dict(segment=r['segment_id'],left=a,right=b,route=seg['segment_name'],trips=int(r['trips_per_year'])))
assert len(legs)==3
out=dict(projected_crs='EPSG:26918',nearest_two_units_m=distances,legs=legs,connected=nx.is_connected(g),references={})
for plan in ('cd118','cd120'):
    out['references'][plan]={str(cd):nx.number_connected_components(g.subgraph(group.index)) for cd,group in u.groupby(plan)}
(s/'NY-harbor-report.json').write_text(json.dumps(out,indent=2)+'\n')
print(out['connected'], {k:max(v.values()) for k,v in out['references'].items()}, distances)
