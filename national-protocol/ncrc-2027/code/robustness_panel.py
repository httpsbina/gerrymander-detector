"""Compare parity midranks for the prior and current map, by contest and tier."""
import argparse
import json
from pathlib import Path
from parity_panel import POSTER, sha
from robustness_data import records

TIERS = {'baseline':'Baseline', 'compactness':'Compactness', 'counties':'County splits'}


def paired(rows, references):
    index = {(x['state'],x['tier'],x['year'],x['plan']):x for x in rows}
    assert len(index)==len(rows) and rows
    groups = []
    for st in sorted({x['state'] for x in rows}):
        prior, current = references[st]
        assert prior != current
        for tier in TIERS:
            if not any(x['state']==st and x['tier']==tier for x in rows):
                continue
            values = {}
            for year in (2020,2024):
                pair = [index[st,tier,year,plan] for plan in (prior,current)]
                assert pair[0]['draws']==pair[1]['draws']
                for r in pair:
                    assert 0 <= r['rank_low'] <= r['midrank'] <= r['rank_high'] <= 100
                values[year] = [x['midrank'] for x in pair]
            groups.append((st,tier,values))
    assert len(groups)*4==len(rows)
    return groups


def render(groups, destination=None):
    import matplotlib as mpl
    mpl.use('Agg')
    from matplotlib import pyplot as plt, font_manager
    from matplotlib.lines import Line2D
    from matplotlib.ticker import PercentFormatter
    for face in ('Arial.ttf','Arial Bold.ttf'):
        font_manager.fontManager.addfont('/System/Library/Fonts/Supplemental/'+face)
    ink='#20252B'
    mpl.rcParams.update({'font.family':'Arial','pdf.fonttype':42,'font.size':14,
                         'text.color':ink,'xtick.color':ink,'ytick.color':ink})
    fig,axes=plt.subplots(1,2,figsize=(16,10),facecolor='white')
    fig.subplots_adjust(left=.196,right=.975,top=.80,bottom=.08,wspace=.135)
    fig.text(.033,.935,'Democratic seats at 50–50  /  Rank among simulated maps',weight='bold',fontsize=25)
    fig.text(.034,.885,'Share of draws with fewer seats plus half of ties',fontsize=17)
    colors=['#45494F','#69429A']
    fig.legend([Line2D([],[],color=c,marker=m,ls='',ms=10,mfc=f)
                for c,m,f in zip(colors,['o','D'],['white',colors[1]])],
               ['Prior map','Current map'],loc='center right',bbox_to_anchor=(.98,.895),
               ncol=2,frameon=False,fontsize=16)
    for ax,year in zip(axes,[2020,2024]):
        ax.set_title(f'{year} presidential votes',fontsize=18,weight='bold',pad=13)
        ax.spines[:].set_visible(False)
        ax.set_xlim(-2,102)
        ax.set_ylim(len(groups)-.5,-.5)
        ax.set_xticks([0,25,50,75,100])
        ax.xaxis.set_major_formatter(PercentFormatter(xmax=100,decimals=0))
        ax.set_yticks([])
        ax.grid(axis='x',color='#DDE4E1',lw=1)
        ax.tick_params(length=0,pad=8)
        for i,(st,tier,values) in enumerate(groups):
            first = i==0 or groups[i-1][0]!=st
            if first and i:
                ax.axhline(i-.5,color='#CDD8D3',lw=1)
            if year==2020:
                if first:
                    ax.text(-.43,i,st,transform=ax.get_yaxis_transform(),va='center',weight='bold')
                ax.text(-.31,i,TIERS[tier],transform=ax.get_yaxis_transform(),va='center')
            a,b=values[year]
            ax.plot([a,b],[i,i],lw=2.2,color='#A3B9AF',zorder=2)
            ax.plot(a,i,'o',ms=13,mfc='white',mec=colors[0],mew=2,zorder=3)
            ax.plot(b,i,'D',ms=7,color=colors[1],zorder=4)
    fig.canvas.draw()
    for label in [*fig.texts,*axes[0].texts,*axes[1].texts,*fig.legends]:
        box=label.get_window_extent()
        assert box.x0>=0 and box.x1<=fig.bbox.width and box.y0>=0 and box.y1<=fig.bbox.height
    hashes={}
    if destination:
        destination.mkdir(exist_ok=True,parents=True)
        for ext in ('pdf','png'):
            p=destination/f'robustness.{ext}'
            fig.savefig(p,dpi=300,facecolor='white')
            hashes[p.name]=sha(p)
    plt.close(fig)
    return hashes


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--references',type=Path,help='JSON state to [prior ID, current ID]')
    a=parser.parse_args()
    if a.check:
        # Synthetic worst-case layout only. Never write figures from preview data.
        render([(s,t,{2020:[0,100],2024:[50,50]}) for s in 'AL CA FL LA NC OH TN TX UT'.split() for t in TIERS])
        print('27-row layout check passed')
    else:
        if not a.references:
            parser.error('Provide verified plan ordering with --references')
        snap=POSTER/'jan03-snapshot.json'
        rows=records(json.loads(snap.read_text()))
        refs=json.loads(a.references.read_text())
        out=POSTER/'figures'
        files=render(paired(rows,refs),out)
        pins=dict(snapshot_sha256=sha(snap),references=refs,files=files,rows=rows,
                  renderer_sha256=sha(Path(__file__)),reader_sha256=sha(Path(__file__).with_name('robustness_data.py')))
        (out/'robustness.json').write_text(json.dumps(pins,indent=2)+'\n')
