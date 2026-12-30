"""Test the identified terminal pair without changing the enrolled topology evidence."""
import json
from pathlib import Path
import geopandas as g
import networkx as nx
import pandas as pd
r=Path(__file__).resolve().parent
p=r.parent/'pilot-data/RI'
units=g.read_file(p/'units.gpkg',ignore_geometry=True).set_index('unit_id')
edges=pd.read_csv(p/'rook.csv',dtype=str)
graph=nx.from_pandas_edgelist(edges,*edges.columns)
graph.add_nodes_from(units.index)
left='44009|442201|2|0'
right,=json.loads((r/'RI/galilee-road-candidates.json').read_text())['units_intersecting_street']
assert units.loc[left,'county']==units.loc[right,'county'] and units.loc[left,'RI2022']==units.loc[right,'RI2022']
before=nx.number_connected_components(graph)
graph.add_edge(left,right)
result=dict(left=left,right=right,components_before=before,components_with_edge=nx.number_connected_components(graph),
            districts_connected_with_edge={str(k):nx.is_connected(graph.subgraph(t.index)) for k,t in units.groupby('RI2022')},
            eligibility='pending a permitted source confirming year-round operation')
(r/'RI/ferry-edge-screen.json').write_text(json.dumps(result,indent=2))
print(result)
