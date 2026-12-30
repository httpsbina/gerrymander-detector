"""Find documented year-round ferry edges between distinct geographic components."""
import json
from pathlib import Path
import geopandas as gp
import networkx as nx
import pandas as pd
from shapely.geometry import Point

ROOT=Path(__file__).resolve().parent
SRC=ROOT/'ferry-audit'


def screen(state):
    stage=ROOT/state/'overnight-geography'
    units=gp.read_file(stage/'units.gpkg').set_index('unit_id',verify_integrity=True)
    graph=nx.from_pandas_edgelist(pd.read_csv(stage/'rook.csv'),'left','right')
    graph.add_nodes_from(units.index)
    parts=sorted(nx.connected_components(graph),key=len,reverse=True)
    component={uid:i for i,part in enumerate(parts) for uid in part}
    before=[]
    for i,part in enumerate(parts):
        u=units.loc[sorted(part)]
        before.append(dict(id=i,units=len(part),population=int(u.population.sum()),bounds=u.total_bounds.tolist(),counties=sorted(u.county.unique())))
    terminals=pd.read_csv(SRC/'terminals.csv').set_index('terminal_id',verify_integrity=True)
    terminals=terminals.loc[terminals.term_state.eq(state)].dropna(subset=['longitude','latitude'])
    locations=gp.GeoSeries([Point(r.longitude,r.latitude) for r in terminals.itertuples()],index=terminals.index,crs=4326).to_crs(units.crs)
    endpoints={}
    for term,point in locations.items():
        idx=units.sindex.query(point,predicate='intersects')
        if len(idx)==1:endpoints[term]=units.index[idx[0]]
    seg=pd.read_csv(SRC/'segments.csv').set_index('segment_id',verify_integrity=True)
    ops=pd.read_csv(SRC/'operator-segments.csv')
    eligible=ops.loc[ops.segment_season_start.eq('1-Jan') & ops.segment_season_end.eq('31-Dec') & (ops.passengers.gt(0) | (ops.operator_id.isin([4,5]) & ops.trips_per_year.gt(0)))].merge(seg,left_on='segment_id',right_index=True)
    evidence=[]
    for row in eligible.itertuples():
        if row.seg_terminal1_id not in terminals.index or row.seg_terminal2_id not in terminals.index:continue
        a=endpoints.get(row.seg_terminal1_id);b=endpoints.get(row.seg_terminal2_id)
        if a and b and component[a]!=component[b]:
            evidence.append(dict(segment=int(row.segment_id),name=row.segment_name,operator=int(row.operator_id),passengers=int(row.passengers) if pd.notna(row.passengers) else None,trips_per_year=int(row.trips_per_year) if pd.notna(row.trips_per_year) else None,season='1-Jan through 31-Dec',terminal_ids=[row.seg_terminal1_id,row.seg_terminal2_id],left=a,right=b,components=[component[a],component[b]]))
            graph.add_edge(a,b)
    output=dict(state=state,components=before,routes=evidence,components_with_ferries=nx.number_connected_components(graph),
                inputs={p.name:json.loads(p.read_text()) for p in SRC.glob('*.csv.receipt.json')},
                ambiguous_or_unmapped_terminals=sorted(set(terminals.index)-set(endpoints)))
    (stage/'ferry-screen.json').write_text(json.dumps(output,indent=2)+'\n')
    return output


if __name__=='__main__':
    import sys
    for state in sys.argv[1:]:
        result=screen(state)
        print(state,[(p['id'],p['population'],[round(x,2) for x in p['bounds']]) for p in result['components']])
        print([(r['name'],r['components']) for r in result['routes']])
