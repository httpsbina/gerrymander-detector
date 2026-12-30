"""Render the parity distribution for a pinned baseline after poster cutoff."""
import argparse, csv, hashlib, json
from collections import Counter
from pathlib import Path

POSTER = Path(__file__).resolve().parents[1]
ROOT = POSTER.parent
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def distribution(state, race, preview):
    result=ROOT/'enacted-results'/f'{state}-baseline-results.csv'
    provenance=result.with_name(f'{state}-baseline-provenance.json')
    info=json.loads(provenance.read_text())
    assert sha(result)==info['results_sha256']
    name,pin=next(iter(info['manifests'].items()))
    if not preview:
        snapshot=json.loads((POSTER/'jan03-snapshot.json').read_text())
        row,=[x for x in snapshot['tiers'] if x['state']==state and x['tier']=='baseline']
        assert row['status']=='frozen' and row['receipts'][name]==pin
    path=ROOT/name
    assert sha(path)==pin
    m=json.loads(path.read_text())
    assert m['status']=='frozen' and m['state']==state and m['tier']=='baseline'
    run=path.parents[2]
    metric=f'pres{race}.parity_seats'
    with result.open() as f:
        refs=[x for x in csv.DictReader(f) if x['metric']==metric]
    assert len(refs)==2
    count=Counter()
    burn=m['protocol']['burn_in']
    for i,head in enumerate(m['chain_heads']):
        parent=None
        for end in range(100,m['steps']+1,100):
            p=run/f'chain-{i}'/f'{end:08d}'/'receipt.json'
            rec=json.loads(p.read_text())
            assert rec['parent']==parent and rec['end']==end and rec['identity']['chain']==i
            parent=sha(p)
            trace=p.with_name('trace.csv')
            assert sha(trace)==rec['files']['trace.csv']
            with trace.open() as f:
                for step,x in zip(range(end-99,end+1),csv.DictReader(f),strict=True):
                    assert step==int(x['step'])
                    if step>burn:
                        seats=float(x[metric])
                        assert seats.is_integer()
                        count[int(seats)]+=1
        assert parent==head
    n=sum(count.values())
    assert n==8*(m['steps']-burn)
    for x in refs:
        seats=int(float(x['enacted']))
        assert n==int(x['n']) and count[seats]==int(x['tied'])
        assert sum(k for j,k in count.items() if j<seats)==int(x['below'])
    return count,refs,dict(manifest=name,manifest_sha256=pin,results_sha256=sha(result),
        provenance_sha256=sha(provenance),metric=metric,draws=n,frequencies=dict(sorted(count.items())))

def panel(state,race,labels):
    import matplotlib as mpl
    mpl.use('Agg')
    from matplotlib import pyplot as plt, font_manager
    from matplotlib.ticker import PercentFormatter,MaxNLocator
    from matplotlib.lines import Line2D
    count,refs,pins=distribution(state,race,False)
    assert set(labels)=={x['plan'] for x in refs}
    for face in ('Arial.ttf','Arial Bold.ttf'):
        font_manager.fontManager.addfont('/System/Library/Fonts/Supplemental/'+face)
    ink='#20252B'
    mpl.rcParams.update({'font.family':'Arial','pdf.fonttype':42,'font.size':16,
                          'axes.labelcolor':ink,'text.color':ink,'xtick.color':ink,'ytick.color':ink})
    f,ax=plt.subplots(figsize=(12,6.27),facecolor='white')
    f.subplots_adjust(left=.115,right=.97,top=.735,bottom=.18)
    f.text(.045,.91,f'{state}   /   Democratic seats at 50–50',fontsize=25,weight='bold')
    f.text(.047,.846,f'{race} presidential votes    ·    {pins["draws"]:,} baseline draws',fontsize=15)
    ax.set_axisbelow(True)
    ax.grid(axis='y',color='#DFE3E1')
    ax.spines[:].set_visible(False)
    ax.bar(list(count),[v/pins['draws'] for v in count.values()],width=.78,color='#A3B9AF')
    ax.yaxis.set_major_formatter(PercentFormatter(xmax=1,decimals=0))
    ax.yaxis.set_major_locator(MaxNLocator(5))
    seats={x['plan']:int(float(x['enacted'])) for x in refs}
    lo=min(*count,*seats.values());hi=max(*count,*seats.values())
    ax.set_xlim(lo-.8,hi+.8)
    ax.set_xticks(range(lo,hi+1,max(1,(hi-lo+12)//13)))
    ax.set_xlabel('Democratic seats',labelpad=10)
    ax.set_ylabel('Share of draws',labelpad=10)
    handles=[]
    for key,color,style in zip(labels,('#45494F','#69429A'),('--','-'),strict=True):
        value=seats[key]
        handles.append(Line2D([],[],color=color,ls=style,lw=3,label=f'{labels[key]}   ({value})'))
        ax.axvline(value,color=color,ls=style,lw=3,zorder=4 if style=='--' else 3)
    legend=f.legend(handles=handles,loc='upper center',bbox_to_anchor=(.5,.83),ncol=2,frameon=False,fontsize=15)
    f.canvas.draw()
    assert legend.get_window_extent().width<.98*f.bbox.width
    out=POSTER/'figures'/state
    out.mkdir(exist_ok=True,parents=True)
    base=out/f'{state}-{race}-parity'
    for fmt in ('pdf','png'):
        file=base.with_suffix('.'+fmt)
        f.savefig(file,dpi=300,facecolor='white')
        pins[file.name]=sha(file)
    plt.close(f)
    pins.update(labels=labels,script_sha256=sha(Path(__file__)),snapshot_sha256=sha(POSTER/'jan03-snapshot.json'))
    base.with_suffix('.json').write_text(json.dumps(pins,indent=2)+'\n')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('state')
    parser.add_argument('--race',default='2024',choices=['2020','2024'])
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--plans',nargs=2,help='Prior and current plan IDs with labels, each ID=label')
    a=parser.parse_args()
    if a.check:
        print(distribution(a.state,a.race,True)[2])
    elif a.plans:
        panel(a.state,a.race,dict(x.split('=',1) for x in a.plans))
    else:parser.error('Supply --check or --plans')
