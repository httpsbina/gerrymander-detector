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
reference=load('reference_0')
np.testing.assert_allclose(direct(reference),floor,atol=1e-12,rtol=0)

out=here/'PA-corrected-shares';out.mkdir(exist_ok=True)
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
        labels=np.full(len(ids),-1,dtype=np.int32);hits=draws=0;score=None;closest=1.
        for seg,head in campaign.segments(folder,end,ident):
            with (seg/'trace.csv').open() as f,(seg/'deltas.jsonl').open() as g:
                for row,delta in zip(csv.DictReader(f),g,strict=True):
                    step=int(row['step']);delta=json.loads(delta)
                    for node,v in delta.items():labels[int(node)]=v
                    if step<=P['burn_in']:continue
                    if delta or score is None:score=direct(labels)
                    closest=min(abs(score-floor),closest)
                    draws+=1;hits+=int(score>=floor)
            with (seg/'state.pkl').open('rb') as f:np.testing.assert_array_equal(pickle.load(f)[0],labels)
        assert draws==max(0,end-P['burn_in'])
        results.append(dict(chain=c,head=head,step=end,draws=draws,hits=hits,closest_to_floor=closest))
        (out/f'{weight}-chain-{c}.json').write_text(json.dumps(results[-1],indent=2)+'\n')
        print(weight,c,draws,hits,flush=True)
    file=out/f'{weight}.json'
    file.write_text(json.dumps(dict(weight=weight,floor=floor,geometry=gate['identity']['inputs']['units.gpkg'],numeric_manifest=digest(cache/'manifest.json'),chains=results,hits=sum(x['hits'] for x in results),retained=sum(x['draws'] for x in results)),indent=2)+'\n')
