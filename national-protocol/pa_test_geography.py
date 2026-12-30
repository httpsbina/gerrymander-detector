"""PA selection uses numeric sampling inputs and exact post-sampling GEOS scores."""
import json
import math
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import geopandas as gpd
from gerrychain import Graph
import networkx as nx
import numpy as np
import pandas as pd
import shapely

from protocol import HERE,Inputs,digest,reconcile_population
from campaign import read


def units():
    state=HERE/'pilot-data/PA'
    cfg=read(HERE/'states/PA.json')
    controls=read(state/'controls.json')
    path=state/cfg['units']
    if digest(path)!=controls['files'][path.name]:raise ValueError('Changed geography')
    u=gpd.read_file(path,layer='units').set_index('unit_id',verify_integrity=True).sort_index()
    return u,cfg,controls


def projected(u):
    w,s,e,n=u.to_crs(4326).total_bounds
    return u.to_crs(f'+proj=laea +lat_0={(s+n)/2} +lon_0={(w+e)/2} +datum=WGS84 +units=m').geometry.to_numpy()


class Scorer:
    def __init__(self):
        u,cfg,controls=units()
        self.geom=projected(u)
        self.k=cfg['district_count']
        self.previous=None
        self.districts=np.empty(self.k)

    @lru_cache(maxsize=1024)
    def district(self,members):
        g=shapely.union_all(self.geom[list(members)])
        return 4*math.pi*g.area/g.length**2

    def pp(self,labels):
        changed=range(self.k)
        if self.previous is not None:
            mask=self.previous!=labels
            changed=np.union1d(labels[mask],self.previous[mask])
        for d in changed:
            self.districts[d]=self.district(tuple(np.flatnonzero(labels==d)))
        self.previous=labels.copy()
        return float(self.districts.mean())


def build(directory):
    u,cfg,controls=units()
    src=HERE/'pilot-data/PA'
    for filename,pin in controls['files'].items():
        if digest(src/filename)!=pin:raise ValueError(f'Changed evidence {filename}')
    if not u.geometry.is_valid.all():raise ValueError('Invalid source polygons')
    reconcile_population(cfg,controls,u,src)
    graph=Graph()
    graph.add_nodes_from(range(len(u)))
    ix={v:i for i,v in enumerate(u.index)}
    edges=pd.read_csv(src/'rook.csv',dtype=str)
    for a,b in sorted(edges[['left','right']].itertuples(index=False,name=None)):
        graph.add_edge(ix[a],ix[b])
    for edge in cfg['manual_edges']:graph.add_edge(ix[edge['left']],ix[edge['right']])
    if not nx.is_connected(graph):raise ValueError('Disconnected')
    refs=controls['reference_plans_current_first']
    assert refs==['Carter']
    labels=pd.factorize(u.Carter,sort=True)[0]
    reference=pd.read_csv(HERE/'rollout-dec06/reference-constraints.csv',float_precision='round_trip').query("state=='PA'").iloc[0]
    scorer=Scorer()
    assert abs(scorer.pp(labels)-reference.mean_polsby_popper)<1e-12
    adj=[list(graph[i]) for i in graph]
    arrays=dict(population=u.population.to_numpy(),county=np.asarray(u[cfg['county_column']],dtype=str),
                units=np.asarray(u.index,dtype=str),Carter=labels,offsets=np.cumsum([0,*map(len,adj)]),
                neighbors=np.array([j for a in adj for j in a],dtype='int32'))
    directory.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=directory.parent) as temp:
        stage=Path(temp)/'bundle'; stage.mkdir()
        for name,arr in arrays.items():np.save(stage/f'{name}.npy',arr,allow_pickle=False)
        meta=dict(scope='pre-enrollment geography test; PP from pinned native GEOS postprocessing',
                  config=cfg,pp_floor=float(reference.mean_polsby_popper),split_cap=int(reference.split_counties),
                  source=controls['files'],projected_invalid=int((~shapely.is_valid(scorer.geom)).sum()),
                  implementation=digest(Path(__file__)),arrays={p.name:digest(p) for p in stage.glob('*.npy')})
        (stage/'manifest.json').write_text(json.dumps(meta,indent=2))
        stage.rename(directory)


class NumericGraph(Inputs):
    def __init__(self,path):
        meta=read(path/'manifest.json')
        if meta['implementation']!=digest(Path(__file__)):raise ValueError('PA test implementation changed')
        def load(name):
            f=path/f'{name}.npy'
            if digest(f)!=meta['arrays'][f.name]:raise ValueError('Array changed')
            return np.load(f,mmap_mode='r')
        self.cfg=meta['config'];self.ids=load('units');self.pop=load('population')
        self.counties=load('county');self.refs={'Carter':load('Carter')};self.k=self.cfg['district_count']
        self.pp_floor=meta['pp_floor'];self.split_cap=meta['split_cap'];self.ideal=self.pop.sum()/self.k
        self.graph=Graph()
        self.graph.add_nodes_from((i,dict(population=int(p))) for i,p in enumerate(self.pop))
        offsets,neighbors=load('offsets'),load('neighbors')
        for i in self.graph:
            self.graph.add_edges_from((i,int(j)) for j in neighbors[offsets[i]:offsets[i+1]])
        for i in self.graph:
            adj=self.graph._adj[i]
            for j in neighbors[offsets[i]:offsets[i+1]]:adj[int(j)]=adj.pop(int(j))
        if self.splits(self.refs['Carter'])!=self.split_cap:raise ValueError('Split cap mismatch')

    def score(self,labels):
        # These proposal traces contain no electoral or compactness estimates.
        # The verified retained assignments are scored after sampling.
        return {}
