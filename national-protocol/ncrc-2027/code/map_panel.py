"""Use verified unit projections and reconciled votes for the poster map pair."""
import argparse
import json
from pathlib import Path
import numpy as np
from map_inputs import geometry_source, ROOT, POSTER, sha


def inputs(state,year,preview):
    units,b,plans,unit_pin=geometry_source(state)
    meta=json.loads((b/'manifest.json').read_text())
    proof=ROOT/'enacted-results'/f'{state}-baseline-provenance.json'
    info=json.loads(proof.read_text())
    (manifest,pin),=info['manifests'].items()
    assert sha(ROOT/manifest)==pin
    m=json.loads((ROOT/manifest).read_text())
    assert (state,'baseline','frozen')==(m['state'],m['tier'],m['status'])
    assert m['inputs'][meta['config']['units']]==unit_pin
    if not preview:
        snap=json.loads((POSTER/'jan03-snapshot.json').read_text())
        row,=[r for r in snap['tiers'] if r['state']==state and r['tier']=='baseline']
        assert row['status']=='frozen' and row['receipts'][manifest]==pin
    race='pres'+year
    key=f"votes_{meta['elections'].index(race)}.npy"
    assert sha(b/key)==meta['arrays'][key]
    votes=np.load(b/key,mmap_mode='r')
    pairs=[]
    for plan in plans:
        idx=meta['references'].index(plan)
        labels=np.load(b/f'reference_{idx}.npy',mmap_mode='r')
        assert len(labels)==len(votes) and set(labels)==set(range(meta['districts']))
        counts=np.array([votes[labels==d].sum(axis=0) for d in range(meta['districts'])])
        assert np.all(counts[:,0]!=counts[:,1])
        wins=counts[:,0]>counts[:,1]
        assert wins.sum()==info['unit_scores'][plan][race+'.observed_seats']
        pairs.append((plan,labels,wins))
    return units,pairs,dict(unit_sha256=unit_pin,proof_sha256=sha(proof),manifest_sha256=pin,
                            votes_sha256=sha(b/key),bundle_sha256=sha(b/'manifest.json'))


def render(state,year):
    import geopandas as gp
    import pandas as pd
    import matplotlib as mpl
    mpl.use('Agg')
    from matplotlib import pyplot as plt, font_manager
    units,pairs,pins=inputs(state,year,False)
    shapes=gp.read_file(units,layer='units',columns=['unit_id',*[x[0] for x in pairs]]).set_index('unit_id',verify_integrity=True).sort_index()
    assert shapes.crs and len(shapes)==len(pairs[0][1])
    assert shapes.is_valid.all() and not shapes.is_empty.any()
    for face in ('Arial.ttf','Arial Bold.ttf'):
        font_manager.fontManager.addfont('/System/Library/Fonts/Supplemental/'+face)
    mpl.rcParams.update({'font.family':'Arial','pdf.fonttype':42,'text.color':'#20252B'})
    fig,axes=plt.subplots(1,2,figsize=(12,6.27),facecolor='white')
    fig.subplots_adjust(left=.035,right=.965,top=.735,bottom=.115,wspace=.08)
    fig.text(.044,.91,f'{state}   /   Congressional districts before and after',fontsize=25,weight='bold')
    fig.text(.045,.847,f'{year} presidential votes    ·    Two-party district winners',fontsize=15)
    pins['plans']=[]
    for i,(plan,labels,wins) in enumerate(pairs):
        ax=axes[i]
        assert np.array_equal(pd.factorize(shapes[plan],sort=True)[0],labels)
        districts=shapes[['geometry']].dissolve(by=labels).sort_index().to_crs(5070)
        assert list(districts.index)==list(range(len(wins)))
        assert districts.is_valid.all() and not districts.is_empty.any()
        districts.plot(ax=ax,color=np.where(wins,'#3A78A6','#C46355'),edgecolor='white',linewidth=.6)
        ax.set_axis_off()
        if i==0: limits=(*ax.get_xlim(),*ax.get_ylim())
        ax.set_xlim(limits[:2]);ax.set_ylim(limits[2:])
        x=.26+i*.48
        fig.text(x,.767,['Prior map','Current map'][i],ha='center',fontsize=18,weight='bold',color=['#45494F','#69429A'][i])
        fig.text(x-.02,.055,f"{int(wins.sum())} {('Harris' if year=='2024' else 'Biden')}",ha='right',fontsize=16,weight='bold',color='#3A78A6')
        fig.text(x+.02,.055,f'{int((~wins).sum())} Trump',fontsize=16,weight='bold',color='#AC4F43')
        pins['plans'].append(dict(id=plan,democratic_seats=int(wins.sum()),districts=len(wins)))
    out=POSTER/'figures'/state
    out.mkdir(exist_ok=True,parents=True)
    base=out/f'{state}-{year}-maps'
    for fmt in ('pdf','png'):
        p=base.with_suffix('.'+fmt)
        fig.savefig(p,dpi=300,facecolor='white')
        pins[p.name]=sha(p)
    plt.close(fig)
    pins.update(script_sha256=sha(Path(__file__)),snapshot_sha256=sha(POSTER/'jan03-snapshot.json'))
    base.with_suffix('.json').write_text(json.dumps(pins,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('state')
    parser.add_argument('--race',default='2024',choices=['2020','2024'])
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    if args.check:
        print(args.state,args.race,[(p,int(w.sum())) for p,l,w in inputs(args.state,args.race,True)[1]])
    else:
        render(args.state,args.race)
