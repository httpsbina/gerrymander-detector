"""Score and propose in each worker from a verified read-only numeric bundle."""
import argparse
import csv
from itertools import combinations
import math
import pickle
from copy import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import networkx as nx
import numpy as np
import shapely
from gerrychain import Graph
from protocol import HERE, Inputs, P, digest


def original(state):
    if state == 'TX-engineering':
        from time_texas import inputs
        data, sources = inputs()
        data.hashes = {str(p.relative_to(HERE.parent)): digest(p) for p in sources}
        data.deviations = {}
        data.pp_floor = min(data.pp(x) for x in data.refs.values())
        data.split_cap = max(data.splits(x) for x in data.refs.values())
        return data
    cfg = json.loads((HERE/'states'/f'{state}.json').read_text())
    return Inputs(cfg, HERE/'pilot-data'/state)


def geographic_arrays(data):
    """Area/perimeter contributions of intersecting units.

    Ordinary polygon neighbors lose twice their shared boundary on union.
    For overlaps and line remnants, precompute the local union correction by
    inclusion/exclusion. A higher-order correction needs positive-length or
    area contact among every pair, so only contact cliques can contribute.
    """
    geometry=data.geometry
    areas=shapely.area(geometry)
    perimeters=shapely.length(geometry)
    tree=shapely.STRtree(geometry)
    left,right=tree.query(geometry,predicate='intersects')
    mask=left<right
    left,right=left[mask],right[mask]
    shapes=shapely.get_type_id(geometry)
    graph=nx.Graph()
    boundary={}
    for start in range(0,len(left),256):
        a,b=left[start:start+256],right[start:start+256]
        common=shapely.intersection(geometry[a],geometry[b])
        for i,j,g in zip(a,b,common):
            if g.length or g.area:
                pair=(int(i),int(j))
                graph.add_edge(*pair)
                if not g.area and shapes[i] in (3,6) and shapes[j] in (3,6):
                    boundary[pair]=g.length
    contributions={(i,):(areas[i],perimeters[i]) for i in range(len(areas))}
    by_size={}
    for clique in nx.enumerate_all_cliques(graph):
        size=len(clique)
        if size<2:continue
        key=tuple(sorted(clique))
        if key in boundary:
            values=(0.,-2*boundary[key])
        else:
            if size>2:
                common=shapely.intersection_all(geometry[list(key)])
                if not (common.length or common.area):continue
            union=shapely.union_all(geometry[list(key)])
            parts=[contributions.get(k,(0.,0.)) for n in range(1,size) for k in combinations(key,n)]
            values=(union.area-math.fsum(v[0] for v in parts),
                    union.length-math.fsum(v[1] for v in parts))
        contributions[key]=values
        by_size.setdefault(size,[]).append((key,values))
    arrays=dict(unit_area=areas,unit_perimeter=perimeters)
    for size,rows in by_size.items():
        arrays[f'members_{size}']=np.array([k for k,v in rows],dtype=np.int32)
        arrays[f'area_delta_{size}']=np.array([v[0] for k,v in rows])
        arrays[f'perimeter_delta_{size}']=np.array([v[1] for k,v in rows])
    return arrays


class NumericShapes:
    def __init__(self,load,sizes):
        self.area=load('unit_area')
        self.perimeter=load('unit_perimeter')
        self.terms=[(load(f'members_{n}'),load(f'area_delta_{n}'),load(f'perimeter_delta_{n}')) for n in sizes]

    def compactness(self,labels,district):
        inside=labels==district
        area=self.area[inside].sum()
        perimeter=self.perimeter[inside].sum()
        for members,delta_area,delta_perimeter in self.terms:
            mask=np.all(inside[members],axis=1)
            area+=delta_area[mask].sum()
            perimeter+=delta_perimeter[mask].sum()
        return 4*math.pi*area/perimeter**2


def build(data, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp)/'bundle'
        stage.mkdir()
        nodes = list(data.graph)
        if nodes != list(range(len(data.ids))):
            raise ValueError('Graph differs from the unit indexing')
        neighbors = [list(data.graph[node]) for node in nodes]
        # Empty units have no population center. Their coordinates are unused.
        xy = np.full((len(nodes), 2), np.nan)
        for axis in range(2):
            total = np.bincount(data.point_units, weights=data.mass*data.xy[:,axis], minlength=len(nodes))
            np.divide(total,data.resident_pop,out=xy[:,axis],where=data.resident_pop>0)
        arrays = dict(population=data.pop, county=np.asarray(data.counties,dtype=str),
                      units=np.asarray(data.ids,dtype=str), centroids=xy,
                      offsets=np.cumsum([0, *map(len,neighbors)],dtype=np.int64),
                      neighbors=np.array([n for row in neighbors for n in row],dtype=np.int32))
        arrays.update(geographic_arrays(data))
        arrays.update(point_units=data.point_units,mass=data.mass,xy=data.xy,
                      sample_units=data.sample_units,distances=data.distances)
        arrays.update({f'votes_{i}':v for i,v in enumerate(data.votes.values())})
        arrays.update({f'reference_{i}':v for i,v in enumerate(data.refs.values())})
        for name, array in arrays.items():
            np.save(stage/f'{name}.npy',array,allow_pickle=False)
        meta=dict(config=data.cfg, districts=data.k,elections=list(data.votes), references=list(data.refs),
                  radius=data.radius, reference_pp=[data.pp(x) for x in data.refs.values()],
                  correction_sizes=sorted(int(key.split("_")[1]) for key in arrays if key.startswith("members_")),
                  input_hashes=data.hashes, release=digest(HERE/'release.json'), ideal=data.ideal,
                  pp_floor=data.pp_floor,split_cap=data.split_cap,deviations=data.deviations,
                  arrays={p.name:digest(p) for p in sorted(stage.glob('*.npy'))})
        (stage/'manifest.json').write_text(json.dumps(meta,indent=2,sort_keys=True)+'\n')
        if destination.exists():
            if (destination/'manifest.json').read_bytes()!=(stage/'manifest.json').read_bytes():
                raise ValueError(f'Existing bundle differs: {destination}')
        else:
            stage.rename(destination)


class Compact(Inputs):
    def __init__(self, path):
        meta=json.loads((path/'manifest.json').read_text())
        if meta['release'] != digest(HERE/'release.json'):
            raise ValueError('Stale compact release')
        def load(name):
            f=path/f'{name}.npy'
            if digest(f)!=meta['arrays'][f.name]:raise ValueError(f'Changed array {name}')
            return np.load(f,mmap_mode='r',allow_pickle=False)
        self.cfg=meta['config']
        self.k=meta['districts']
        self.ids=load('units')
        self.pop=load('population')
        self.counties=load('county')
        self.centroids=load('centroids')
        self.votes={name:load(f'votes_{i}') for i,name in enumerate(meta['elections'])}
        self.refs={name:load(f'reference_{i}') for i,name in enumerate(meta['references'])}
        self.hashes=meta['input_hashes']
        self.pp_floor,self.split_cap=meta['pp_floor'],meta['split_cap']
        self.deviations,self.ideal=meta['deviations'],meta['ideal']
        graph=Graph()
        graph.add_nodes_from((i,{'population':int(v)}) for i,v in enumerate(self.pop))
        offsets,neighbors=load('offsets'),load('neighbors')
        for i in graph:
            graph.add_edges_from((i,int(j)) for j in neighbors[offsets[i]:offsets[i+1]])
        # NetworkX traversal order affects the fixed-seed spanning tree.
        for i in graph:
            adj=graph._adj[i]
            for j in neighbors[offsets[i]:offsets[i+1]]:
                adj[int(j)]=adj.pop(int(j))
        self.graph=graph
        self.radius=meta['radius']
        self.reference_pp=meta['reference_pp']
        for field in ('point_units','mass','xy','sample_units','distances'):
            setattr(self,field,load(field))
        self.resident_pop=np.bincount(self.point_units,weights=self.mass,minlength=len(self.pop))
        self._shapes=NumericShapes(load,meta['correction_sizes'])

    def pp(self,labels):
        # Preserve exact equality with the original GEOS reference floor.
        for ref,value in zip(self.refs.values(),self.reference_pp):
            if np.array_equal(ref,labels):
                return value
            # A complete relabeling represents the same geographic plan.
            if len(np.unique(ref*self.k+labels))==self.k and len(np.unique(labels))==self.k:
                return value
        return float(np.mean([self._shapes.compactness(labels,j) for j in range(self.k)]))


def validate(data,path,receipt):
    """Compare both executions including actual proposals, accepted assignments and all scores."""
    from campaign import run_chain
    from mac_sweep import host_sample
    from time import monotonic
    compact=Compact(path)
    start=monotonic()
    rows=[]
    def guard(phase,step):
        if phase=='logging' and step%10==0 and host_sample()[0]!=1:
            raise RuntimeError('Validation interrupted by kernel pressure')
    with TemporaryDirectory() as tmp:
        for tier,steps in [('baseline',1001),('compactness',501),('counties',501)]:
            # An initial state consumes no proposal. Use a whole number of segments.
            end=((steps+99)//100)*100
            roots=[]
            for name,engine in [('original',copy(data)),('compact',compact)]:
                root=Path(tmp)/tier/name
                root.mkdir(parents=True)
                run_chain(root,engine,{'engineering':'compact-parity'},tier,0,end,guard)
                roots.append(root/'chain-0')
            segments=[]
            for stop in range(100,end+1,100):
                left,right=[p/f'{stop:08d}' for p in roots]
                for filename in ('deltas.jsonl',):
                    if digest(left/filename)!=digest(right/filename):
                        raise ValueError(f'{tier} draw mismatch in {stop} {filename}')
                with (left/'trace.csv').open() as a,(right/'trace.csv').open() as b:
                    x,y=csv.DictReader(a),csv.DictReader(b)
                    assert x.fieldnames==y.fieldnames
                    for lx,ly in zip(x,y,strict=True):
                        for col in lx:
                            if col=='mean_polsby_popper':
                                if not math.isclose(float(lx[col]),float(ly[col]),rel_tol=1e-12,abs_tol=1e-12):
                                    raise ValueError(f'Polsby-Popper differs at {lx["step"]}')
                            elif lx[col]!=ly[col]:
                                raise ValueError(f'{col} differs at {lx["step"]}')
                with (left/'state.pkl').open('rb') as a,(right/'state.pkl').open('rb') as b:
                    la,ra=pickle.load(a);lb,rb=pickle.load(b)
                    np.testing.assert_array_equal(la,lb)
                    if ra!=rb:raise ValueError('RNG diverged')
                segments.append({f:digest(left/f) for f in ('trace.csv','deltas.jsonl')})
            rows.append(dict(tier=tier,draws=end-1,segments=segments))
    result=dict(bundle=digest(path/'manifest.json'),implementation=digest(Path(__file__)),
                draws=sum(r['draws'] for r in rows),tiers=rows,elapsed_seconds=monotonic()-start)
    receipt.parent.mkdir(parents=True,exist_ok=True)
    tmp=receipt.with_suffix('.tmp')
    tmp.write_text(json.dumps(result,indent=2)+'\n')
    tmp.replace(receipt)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('state')
    parser.add_argument('bundle',type=Path)
    parser.add_argument('--validate',type=Path)
    args=parser.parse_args()
    data=original(args.state)
    build(data,args.bundle)
    if args.validate:validate(data,args.bundle,args.validate)
