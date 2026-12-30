from pathlib import Path
import networkx as nx,pandas as pd,geopandas as gp,json
R=Path(__file__).resolve().parent
for state in ['AL','RI','TX','NC','PA']:
 p=R.parent/'pilot-data'/state
 if not (p/'rook.csv').exists():continue
 u=gp.read_file(p/'units.gpkg',ignore_geometry=True).set_index('unit_id')
 e=pd.read_csv(p/'rook.csv',dtype=str)
 g=nx.Graph();g.add_nodes_from(u.index);g.add_edges_from(e.itertuples(index=False,name=None))
 if state=='PA':g.add_edge('091:001123:1|0','091:001123:1|1')
 detail={}
 for ref in ['state',*u.columns.difference(['county','population'])]:
  groups=[('all',u)] if ref=='state' else u.groupby(ref)
  for label,group in groups:
   cs=sorted(nx.connected_components(g.subgraph(group.index)),key=len,reverse=True)
   if len(cs)>1:detail[f'{ref}/{label}']=[dict(units=sorted(c),population=int(group.loc[list(c),'population'].sum())) for c in cs[1:]]
 print(state,[(k,[(len(v['units']),v['population'],v['units'][:2]) for v in vs][:8]) for k,vs in detail.items()])
 (R/state/'topology-review.json').write_text(json.dumps(detail,indent=2))
