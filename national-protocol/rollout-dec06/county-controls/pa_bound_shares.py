"""Replay PA selection traces on the enrolled block geometry, verifying every checkpoint."""
import csv,hashlib,json,math,pickle,sys
from pathlib import Path
import geopandas as gp
import numpy as np
import shapely
from enacted_repair import digest,projected

here=Path(__file__).resolve().parent
trial=here.parent/'surcharge-selection'
sys.path.insert(0,str(here.parent/'population-release'))
import campaign
from protocol import P
cache=here/'mmap-bundles/PA/bundle'
selection=trial/'geography-bundles/PA'
state=next((here/'block-repair-bundles').glob('*/PA'))
gate=json.loads((here/'PA-block-gate.json').read_text())
floor=gate['compactness_floor']
manifest=json.loads((cache/'manifest.json').read_text())
assert manifest['input_hashes']==gate['identity']['inputs']
def load(name):
    path=cache/(name+'.npy')
    assert digest(path)==manifest['arrays'][path.name]
    return np.load(path,mmap_mode='r')
ids=load('units');np.testing.assert_array_equal(ids,np.load(selection/'units.npy'))
u=gp.read_file(state/'units.gpkg').set_index('unit_id',verify_integrity=True).loc[ids]
geom=projected(u).geometry.to_numpy()
k=17
from functools import lru_cache
@lru_cache(maxsize=65536)
def district(key):
    selected=np.frombuffer(key,dtype=np.int32)
    g=shapely.union_all(geom[selected])
    return 4*math.pi*g.area/g.length**2
def direct(labels):
    return np.mean([district(np.flatnonzero(labels==j).astype(np.int32).tobytes()) for j in range(k)])
# For each unit, its boundary farther than one centimetre from every
# other district member is exposed on the union. Subtracting pairwise
# covered lengths counts some portions more than once, so the remainder
# is a lower bound for district perimeter. Sum of unit areas bounds
# district area from above. Only an upper bound below the floor can skip GEOS.
areas=shapely.area(geom);lengths=shapely.length(geom)
tree=shapely.STRtree(geom)
left,right=tree.query(geom,predicate='dwithin',distance=.02)
keep=left!=right;left,right=left[keep],right[keep]
boundaries=shapely.boundary(geom)
buffers=shapely.buffer(geom,.01)
covered=np.empty(len(left))
for start in range(0,len(left),512):
    take=slice(start,start+512)
    covered[take]=shapely.length(shapely.intersection(boundaries[left[take]],buffers[right[take]]))
# Round outward at per-unit and per-contact scale.
areas=np.nextafter(areas,np.inf)+1e-6
lengths=np.nextafter(lengths,0.)-1e-5
covered=np.nextafter(covered,np.inf)+1e-5
def upper(labels):
    area=np.bincount(labels,weights=areas,minlength=k)
    shared=labels[left]==labels[right]
    perimeter=np.bincount(labels,weights=lengths,minlength=k)-np.bincount(labels[left[shared]],weights=covered[shared],minlength=k)
    return np.mean(np.minimum(1.,4*np.pi*area/np.maximum(perimeter,1e-20)**2))+1e-12
reference=load('reference_0')
np.testing.assert_allclose(direct(reference),floor,atol=1e-12,rtol=0)

out=here/'PA-certified-shares';out.mkdir(exist_ok=True)
prior=json.loads((selection/'manifest.json').read_text())
assert digest(selection/'units.npy')==prior['arrays']['units.npy']
for weight in (.5,.75,1.,1.5):
    results=[]
    for c in range(8):
        folder=trial/'PA'/str(weight)/f'chain-{c}'
        receipts=sorted(folder.glob('[0-9]*/receipt.json'))
        if not receipts:continue
        end=int(receipts[-1].parent.name)
        ident=campaign.read(receipts[0])['identity']
        assert ident['run']['bundle']==digest(selection/'manifest.json') and ident['run']['weight']==weight and ident['chain']==c and ident['run']['state']=='PA'
        labels=np.full(len(ids),-1,dtype=np.int32);hits=draws=0;score=None;closest=1.;n_exact=0;n_excluded=0;n_checks=0
        for seg,head in campaign.segments(folder,end,ident):
            with (seg/'trace.csv').open() as f,(seg/'deltas.jsonl').open() as g:
                for row,delta in zip(csv.DictReader(f),g,strict=True):
                    step=int(row['step']);delta=json.loads(delta)
                    for node,v in delta.items():labels[int(node)]=v
                    if step<=P['burn_in']:continue
                    if delta or score is None:
                        limit=upper(labels)
                        if limit>=floor or step in (P['burn_in']+1,end) or step%499==0:
                            score=direct(labels)
                            if score>limit:raise ValueError(f'Bound violated at {weight}/{c}/{step}: {score} > {limit}')
                            n_exact+=1
                            if limit<floor:n_checks+=1
                        else:
                            score=limit
                            n_excluded+=1
                    closest=min(abs(score-floor),closest)
                    draws+=1;hits+=int(score>=floor)
            with (seg/'state.pkl').open('rb') as f:np.testing.assert_array_equal(pickle.load(f)[0],labels)
        assert draws==max(0,end-P['burn_in'])
        results.append(dict(chain=c,head=head,step=end,draws=draws,hits=hits,exact_evaluations=n_exact,upper_bound_exclusions=n_excluded,exclusion_spot_checks=n_checks))
        (out/f'{weight}-chain-{c}.json').write_text(json.dumps(results[-1],indent=2)+'\n')
        print(weight,c,draws,hits,flush=True)
    file=out/f'{weight}.json'
    file.write_text(json.dumps(dict(weight=weight,floor=floor,geometry=gate['identity']['inputs']['units.gpkg'],numeric_manifest=digest(cache/'manifest.json'),chains=results,hits=sum(x['hits'] for x in results),retained=sum(x['draws'] for x in results)),indent=2)+'\n')
