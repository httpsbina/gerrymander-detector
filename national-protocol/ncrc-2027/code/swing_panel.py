"""NCRC seats–votes panel from verified pointwise baseline percentiles."""
import argparse
import json
from pathlib import Path
from parity_panel import POSTER, ROOT, sha
import swing_band


def verified(state, year):
    path = POSTER/'bands'/f'{state}-{year}.json'
    data = json.loads(path.read_text())
    snapshot = POSTER/'jan03-snapshot.json'
    assert sha(snapshot)==data['snapshot_sha256']
    row, = [r for r in json.loads(snapshot.read_text())['tiers']
            if r['state']==state and r['tier']=='baseline']
    assert data['state']==state and data['year']==year and row['status']=='frozen'
    assert data['script_sha256']==sha(Path(swing_band.__file__))
    proof = ROOT/'enacted-results'/f'{state}-baseline-provenance.json'
    assert data['provenance_sha256']==sha(proof)
    info = json.loads(proof.read_text())
    (manifest, digest), = info['manifests'].items()
    assert row['receipts'][manifest]==digest==data['manifest_sha256']==sha(ROOT/manifest)
    assert set(data['enacted'])==set(info['unit_scores'])
    grid = data['percent']
    assert grid==sorted(set(grid)) and 50 in grid
    for ref, curve in data['enacted'].items():
        assert curve[grid.index(50)]==info['unit_scores'][ref][f'pres{year}.parity_seats']
    q = data['percentiles']
    for curve in [*q.values(),*data['enacted'].values()]:
        assert len(curve)==len(grid) and curve==sorted(curve)
    assert all(a<=b<=c for a,b,c in zip(q['5'],q['50'],q['95'],strict=True))
    return data,sha(path)


def panel(state, year, labels):
    import matplotlib as mpl
    mpl.use('Agg')
    from matplotlib import pyplot as plt, font_manager
    from matplotlib.ticker import PercentFormatter, MaxNLocator
    data, pin = verified(state,year)
    assert len(labels)==2 and set(labels)==set(data['enacted'])
    for face in ('Arial.ttf','Arial Bold.ttf'):
        font_manager.fontManager.addfont('/System/Library/Fonts/Supplemental/'+face)
    ink = '#20252B'
    mpl.rcParams.update({'font.family':'Arial','pdf.fonttype':42,'font.size':16,
                          'axes.labelcolor':ink,'text.color':ink,'xtick.color':ink,'ytick.color':ink})
    f,ax = plt.subplots(figsize=(12,6.27),facecolor='white')
    f.subplots_adjust(left=.115,right=.96,top=.735,bottom=.18)
    f.text(.045,.91,f'{state}   /   Democratic seats by statewide vote share',fontsize=25,weight='bold')
    f.text(.047,.846,f'{year} presidential votes    ·    {data["n"]:,} baseline draws',fontsize=15)
    grid,q = data['percent'],data['percentiles']
    ax.set_axisbelow(True)
    ax.grid(axis='y',color='#DFE3E1')
    ax.spines[:].set_visible(False)
    ax.fill_between(grid,q['5'],q['95'],step='post',color='#CCE0D7',label='Simulated 5th–95th percentiles')
    ax.axvline(50,color='#788981',lw=1.25,ls=':')
    for ref,color,style in zip(labels,('#45494F','#69429A'),('--','-'),strict=True):
        curve = data['enacted'][ref]
        z = 4 if style=='--' else 3
        ax.step(grid,curve,where='post',lw=2.7,color=color,ls=style,label=labels[ref],zorder=z)
        ax.plot(50,curve[grid.index(50)],marker='o',mfc='white' if z==4 else color,
                color=color,ms=6 if z==4 else 10,mew=2,zorder=z+2)
    ax.set_xlim(grid[0],grid[-1])
    ax.set_xticks(range(int(grid[0]),int(grid[-1])+1,2))
    ax.xaxis.set_major_formatter(PercentFormatter(xmax=100,decimals=0))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6,integer=True))
    ax.set_xlabel('Democratic share of the two-party vote',labelpad=10)
    ax.set_ylabel('Democratic seats',labelpad=10)
    legend=f.legend(loc='upper center',bbox_to_anchor=(.5,.83),ncol=3,frameon=False,fontsize=15)
    f.canvas.draw()
    assert legend.get_window_extent().width<.98*f.bbox.width
    out=POSTER/'figures'/state
    out.mkdir(exist_ok=True,parents=True)
    base=out/f'{state}-{year}-swing'
    receipt=dict(band_sha256=pin,labels=labels,script_sha256=sha(Path(__file__)),
                 snapshot_sha256=data['snapshot_sha256'])
    for fmt in ('pdf','png'):
        file=base.with_suffix('.'+fmt)
        f.savefig(file,dpi=300,facecolor='white')
        receipt[file.name]=sha(file)
    plt.close(f)
    base.with_suffix('.json').write_text(json.dumps(receipt,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('state')
    parser.add_argument('--race',default='2024',choices=['2020','2024'])
    parser.add_argument('--plans',nargs=2,required=True,help='Prior and current plan IDs, each ID=label')
    a=parser.parse_args()
    panel(a.state,a.race,dict(x.split('=',1) for x in a.plans))
