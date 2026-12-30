"""Audit California island endpoints, candidate connections and enacted contiguity."""
import json
from pathlib import Path
import sys

import geopandas as gp
import networkx as nx
import numpy as np
import pandas as pd
import shapely

R=Path(__file__).resolve().parent
CA=R/'CA'
G=CA/'overnight-geography'
S=R/'ferry-audit'
sys.path.insert(0,str(R/'surcharge-selection/release-src'))
from protocol import reference_warnings

def run():
    u=gp.read_file(G/'units.gpkg').set_index('unit_id',verify_integrity=True)
    edges=pd.read_csv(G/'rook.csv')
    graph=nx.from_pandas_edgelist(edges,'left','right')
    graph.add_nodes_from(u.index)
    parts=sorted(nx.connected_components(graph),key=len,reverse=True)
    ids={name:i for i,part in enumerate(parts) for name in part}
    names=gp.read_file(S/'ca-named-islands.geojson').to_crs(u.crs)
    names=gp.sjoin(names,u[['geometry']],how='inner',predicate='within')
    names['component']=names.unit_id.map(ids)
    island_names={i:sorted(set(names.loc[names.component.eq(i),'gaz_name'])) for i in range(1,len(parts))}
    fallback={'Farallon Islands':'farallon-access.html','San Clemente Island':'island-access-study.pdf','San Nicolas Island':'island-access-study.pdf','Santa Barbara Island':'nps-island-schedules.html'}
    metric=u.to_crs(3310)
    groups={}
    trials=[]
    for route in json.loads((G/'ferry-screen.json').read_text())['routes']:
        pair=tuple(sorted([route['left'],route['right']]))
        if pair not in groups:groups[pair]=dict(kind='public year-round ferry',left=pair[0],right=pair[1],routes=[],source='2024 BTS NCFO terminal, operator, segment and operator-segment files')
        groups[pair]['routes'].append(route)
    for a,b in groups:
        graph.add_edge(a,b)
    for name,source in fallback.items():
        matches=[i for i,ns in island_names.items() if name in ns]
        if len(matches)!=1:continue
        i=matches[0]
        county,=u.loc[sorted(parts[i])].county.unique()
        inside=metric.loc[sorted(parts[i])]
        outside=metric.loc[metric.county.eq(county) & ~metric.index.isin(parts[i])]
        a,b=outside.sindex.nearest(inside.geometry,return_all=True)
        distances=shapely.distance(inside.geometry.array[a],outside.geometry.array[b])
        minimum=distances.min()
        near=np.isclose(distances,minimum,atol=1e-5,rtol=0)
        pairs=sorted(set(zip(inside.index[a[near]],outside.index[b[near]])))
        trial=dict(kind='nearest same-county unit',island=name,component=i,county=county,projection='EPSG:3310',distance_m=float(minimum),tied_pairs=pairs,source=source)
        trials.append(trial)
        if len(pairs)==1:
            left,right=pairs[0]
            groups[tuple(sorted((left,right)))]=dict(**trial,left=left,right=right)
            graph.add_edge(left,right)
    diagnostics={}
    for field in ('cd119','cd120'):
        for label,g in u.groupby(field):
            try:
                warning=reference_warnings(graph,g,field)
                if warning:diagnostics[field+'/'+label]=warning
            except ValueError as exc:diagnostics[field+'/'+label]=str(exc)
    obj=dict(islands=island_names,candidates=list(groups.values()),nearest=trials,remaining_state_components=nx.number_connected_components(graph),reference_issues=diagnostics,
             receipts={p.name:json.loads(p.read_text()) for p in S.glob('*.receipt.json') if p.name!='gnis-index.json.receipt.json'})
    (CA/'overnight-water-evidence.json').write_text(json.dumps(obj,indent=2)+'\n')
    print([(i,[n for n in ns if n in fallback]) for i,ns in island_names.items()])
    print('remaining',obj['remaining_state_components'],'references',diagnostics,'unique pairs per fallback',[(r['island'],len(r['tied_pairs'])) for r in trials])

if __name__=='__main__':run()
