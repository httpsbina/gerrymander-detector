"""Apply the prospective edge policy to the staged units and run the geographic gate."""
import json
import os
import sys
from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
from shapely import STRtree

ROOT=Path(__file__).resolve().parent
RELEASE=ROOT/'surcharge-selection/tier-release'
sys.path.insert(0,str(RELEASE))
from gate_checks import inspect
from protocol import digest

def save(path,obj):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj,indent=2)+'\n')
    tmp.replace(path)

def nearest(units,a,b):
    left=units.loc[sorted(a)]
    right=units.loc[sorted(b)]
    pairs,dist=STRtree(right.geometry.array).query_nearest(left.geometry.array,return_distance=True)
    return min((float(gap),*sorted((left.index[i],right.index[j]))) for (i,j),gap in zip(pairs.T,dist))

def build(state):
    source=ROOT/state/'overnight-geography'
    dest=ROOT/state/'tier-geography'
    dest.mkdir(exist_ok=True)
    controls=json.loads((source/'controls.json').read_text())
    cfg=json.loads((RELEASE/'states'/f'{state}.json').read_text())
    for name,pin in controls['files'].items():
        assert digest(source/name)==pin
        if not (dest/name).exists():(dest/name).symlink_to(os.path.relpath(source/name,dest))
    units=gpd.read_file(source/cfg['units']).set_index('unit_id',verify_integrity=True)
    metric=units.estimate_utm_crs()
    units=units.to_crs(metric)
    rook=pd.read_csv(source/'rook.csv',dtype=str)
    graph=nx.from_pandas_edgelist(rook,'left','right')
    graph.add_nodes_from(units.index)
    original=nx.number_connected_components(graph)
    log=[]
    def add(left,right,reason,source_name,details=None):
        if nx.has_path(graph,left,right):return
        before=original-len(log)
        graph.add_edge(left,right)
        log.append(dict(left=left,right=right,method=reason,source=source_name,details=details,
                        distance_m=float(units.geometry[left].distance(units.geometry[right])),
                        components_before=before,components_after=before-1))
    screen=json.loads((source/'ferry-screen.json').read_text())
    for route in screen['routes']:
        add(route['left'],route['right'],'year-round public ferry','ferry-screen.json',route)
    for same in (True,False):
        components=list(nx.connected_components(graph))
        edges=[]
        for i,a in enumerate(components):
            for b in components[i+1:]:
                if same:
                    for county in set(units.loc[sorted(a),'county']) & set(units.loc[sorted(b),'county']):
                        aa={v for v in a if units.at[v,'county']==county}
                        bb={v for v in b if units.at[v,'county']==county}
                        edges.append(nearest(units,aa,bb))
                else:edges.append(nearest(units,a,b))
        for _,a,b in sorted(edges):
            add(a,b,'same-county island or exclave' if same else 'shortest remaining component link','geography-sources.json')
    assert nx.is_connected(graph) and len(log)==original-1
    cfg['manual_edges']=[dict(left=e['left'],right=e['right'],evidence=f"component-edges.json edge {i+1}: {e['method']}") for i,e in enumerate(log)]
    ledger=dict(state=state,crs=metric.to_string(),distance='minimum projected polygon boundary separation in metres; ties by sorted unit IDs',original_components=original,final_components=1,edges=log,geography_sources=json.loads((source/'geography-sources.json').read_text()),ferry_inputs=screen['inputs'])
    if state=='KY':ledger['exclave_road_source']=json.loads((source.parent/'fulton-county-road-map.pdf.receipt.json').read_text())
    save(dest/'component-edges.json',ledger)
    controls['verified_manual_edges']=cfg['manual_edges']
    controls['files']['component-edges.json']=digest(dest/'component-edges.json')
    save(dest/'controls.json',controls);save(dest/'state-config.json',cfg)
    report=inspect(cfg,dest)
    save(dest/'report.json',report)
    for k in ('edges','connected','reference_history'):assert report[k]['status']=='pass',report[k]
    print(state,original,len(log),{k:v['status'] for k,v in report.items() if k.startswith('contiguity/')},flush=True)
if __name__=='__main__':
    for state in sys.argv[1:]:
        build(state)
        if state=='HI':
            import subprocess
            subprocess.run([sys.executable,str(ROOT/'score_hi_reference.py')],check=True)
