from pathlib import Path
import json, re
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import geopandas as gp
import numpy as np
import pandas as pd
from PIL import Image
import sys, hashlib
dest=Path(__file__).resolve().parent
provenance=json.loads((dest.parent/'linkedin-provenance.json').read_text())
archives=[Path(x) for x in sys.argv[1:]]
assert len(archives)==2
for archive, source in zip(archives, provenance['public_boundaries']):
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==source['sha256']
def save(f,name):
    f.savefig(dest/(name+'.pdf'),facecolor='white')
    f.savefig(dest/(name+'.png'),dpi=300,facecolor='white')
    plt.close(f)
mpl.rcParams.update({'font.size':14,'pdf.fonttype':42,'axes.unicode_minus':False})
def chart(f,rect):
    ax=f.add_axes(rect,facecolor=bg)
    ax.spines[['top','left','right']].set_visible(False)
    ax.spines['bottom'].set_color(grid);ax.tick_params(length=0,pad=7,labelsize=13)
    ax.grid(axis='y',color=grid,lw=.8);ax.set_axisbelow(True)
    return ax
t=pd.read_csv('redraw-comparison-20261124/historical/district_tipping_shares.csv').query("state=='tx' and contest=='President' and swing=='proportional'")
band=pd.read_csv('vote-share-comparison-20261124/results/vote_share_grid.csv').query("state=='tx' and contest=='President' and cohort=='Pooled'").sort_values('target_share_pct')
actual=band.original_vote_share_pct.iloc[0]
bg='white'; ink='#20252B'; mute='#52595D'; grid='#DFE3E1'; charcoal='#45494F'; purple='#69429A'; soft='#C7D3CD'; blue='#3A78A6'; red='#C46355'
mpl.rcParams.update({'text.color':ink,'axes.labelcolor':ink,'xtick.color':mute,'ytick.color':mute,'savefig.facecolor':bg})
from matplotlib import font_manager
for filename in ['Arial.ttf','Arial Bold.ttf']:
    font_manager.fontManager.addfont('/System/Library/Fonts/Supplemental/'+filename)
mpl.rcParams['font.family']='Arial'
assert Path(font_manager.findfont('Arial')).stem=='Arial'
def page(title,subtitle):
    f=plt.figure(figsize=(12,6.27),dpi=100,facecolor=bg)
    f.text(.042,.959,title,fontsize=24,linespacing=1.04,fontweight='bold',va='top')
    if subtitle:f.text(.044,.808,subtitle,fontsize=13,color=mute,va='top')
    return f
def foot(f,source):
    f.add_artist(Line2D([.043,.957],[.077,.077],transform=f.transFigure,color=grid))
    f.text(.043,.035,source,fontsize=9.5,color=mute)

wins={}
for plan in t['map'].unique():
    wins[plan]=set(t.loc[(t['map']==plan)&(t.tipping_share_pct<actual),'district'].astype(int))
changed=wins['PLANC2193']^wins['PLANC2333']
assert changed=={9,32,35}
f=page("Texas's 2025 map turns three Harris districts\ninto Trump districts","Black outlines track the same three district numbers in both maps, using 2024 presidential votes.")
from shapely.geometry import Point
lons=[-95.38,-96.80,-97.95]; lats=[29.68,32.87,30.00]
centers=gp.GeoSeries([Point(x,y) for x,y in zip(lons,lats)],crs=4326).to_crs(3083)
for left,title in zip([.168,.413,.605,.797],['Statewide','Houston · 9','Dallas · 32','Austin–San Antonio · 35']):
    f.text(left+.077,.711,title,fontsize=13,ha='center',weight='bold')
for (plan,year,bottom) in [('PLANC2193',2021,.423),('PLANC2333',2025,.119)]:
    geo=gp.read_file(f'/vsizip/{archives[0 if year==2021 else 1].resolve()}/{plan}/{plan}.shp').to_crs(3083)
    ids=geo.District.astype(int)
    n=sum(ids.isin(wins[plan]))
    f.text(.044,bottom+.173,str(year),fontsize=18,weight='bold',color=charcoal if year==2021 else purple)
    f.text(.044,bottom+.109,f'{n} Harris',fontsize=13,color=blue,weight='bold')
    f.text(.044,bottom+.059,f'{38-n} Trump',fontsize=13,color='#AC4F43',weight='bold')
    for j,left in enumerate([.168,.413,.605,.797]):
        ax=f.add_axes([left-.012,bottom,.178,.262])
        if j:
            c=centers.iloc[j-1];w=[55000,54000,90000][j-1];h=w*.78
            from shapely.geometry import box
            frame=box(c.x-w,c.y-h,c.x+w,c.y+h)
            v=geo.clip(frame); ax.set_xlim(c.x-w,c.x+w);ax.set_ylim(c.y-h,c.y+h)
        else:v=geo
        vals=v.District.astype(int);v.plot(ax=ax,color=np.where(vals.isin(wins[plan]),blue,red),edgecolor='white',linewidth=.55,aspect='equal')
        targets=geo.loc[ids.isin(changed if not j else [[9,32,35][j-1]])].boundary
        if j:targets=targets.intersection(frame)
        targets.plot(ax=ax,color='white',linewidth=3 if j else 1.7);targets.plot(ax=ax,color='#222',linewidth=1.65 if j else .85)
        ax.set_axis_off()
foot(f,'Sources: Texas Legislative Council district boundaries · 2024 presidential returns, Redistricting Data Hub')
save(f,'01-texas-district-maps')
f=page('The 2025 map gives Democrats 11 seats at 50–50,\nbut 18 can flip within a 2-point window','Texas congressional seats under proportional shifts in the 2024 presidential vote')
ax=chart(f,[.087,.216,.854,.455])
x=band.target_share_pct.to_numpy();ax.fill_between(x,band.q05,band.q95,step='mid',color=soft)
ax.axvline(50,color='#88918D',ls=':',lw=1.2)
lo=52.56;hi=54.56
for plan,col,ls in [('PLANC2193',charcoal,'--'),('PLANC2333',purple,'-')]:
    th=np.sort(t[t['map']==plan].tipping_share_pct.to_numpy()); xs=np.r_[40.,th[(th>40)&(th<60)],60.]
    ax.step(xs,np.searchsorted(th,xs,side='right'),where='post',color=col,lw=2.6,ls=ls)
assert tuple(np.searchsorted(th,[50,lo,hi]))==(11,15,33)
ax.scatter([50,lo,hi],[11,15,33],s=36,c=purple,edgecolor='white',lw=.7,zorder=6)
assert (t[(t['map']=='PLANC2193')].tipping_share_pct<50).sum()==13
ax.scatter([50],[13],s=38,c=charcoal,edgecolor='white',lw=.7,zorder=6)
ax.annotate('2021: 13 seats at 50%',(50,13),(45.2,24.5),fontsize=12,color=charcoal,arrowprops=dict(arrowstyle='-',color=charcoal))
ax.annotate('2025: 11 seats at 50%',(50,11),(47.0,3.8),fontsize=11.5,color=purple,arrowprops=dict(arrowstyle='-',color=purple))
ax.annotate('15 → 33 seats\n52.56% to 54.56%',(53.7,24),(55.8,10),fontsize=12,color=purple,arrowprops=dict(arrowstyle='-',color=purple,lw=1.2))
ax.set(xlim=(40,60),ylim=(0,39),yticks=[0,10,20,30,38],xticks=[40,45,50,55,60])
ax.set_xticklabels([f'{i}%' for i in (40,45,50,55,60)])
ax.set_xlabel('Democratic share of the statewide two-party vote',fontsize=13,labelpad=7)
f.text(.087,.703,'Democratic seats',fontsize=13,fontweight='bold')
f.legend([Line2D([],[],ls='--',color=charcoal,lw=2.6),Line2D([],[],color=purple,lw=2.6),Patch(facecolor=soft)],['2021 map','2025 map','Middle 90% of simulated maps'],loc='center right',bbox_to_anchor=(.953,.717),ncol=3,frameon=False,fontsize=12,columnspacing=2,handlelength=2)
foot(f,'Source: 31,960 saved Texas maps · 2024 presidential votes · Two-party turnout held fixed')
save(f,'02-texas-votes-and-seats')
counts={int(k):v for k,v in provenance['nc_retained_draw_counts'].items()}
assert sum(counts.values())==410400 and sum(v for k,v in counts.items() if k<=3)==229
f=page("Only 0.06% of simulated plans give Democrats\nas few seats as North Carolina's 2025 map",'District outcomes at a 50–50 statewide split of the 2024 presidential vote')
ax=chart(f,[.092,.211,.847,.466]); xx=sorted(counts); yy=[counts[k]/410400*100 for k in xx]
ax.bar(xx,yy,width=.69,color=[purple if k==3 else charcoal if k==4 else '#9EB5AA' for k in xx],zorder=3)
ax.set(xlim=(2.42,9.58),ylim=(0,51),xticks=xx,yticks=list(range(0,51,10)))
ax.set_yticklabels([f'{k}%' for k in range(0,51,10)])
ax.set_xlabel('Democratic seats out of 14',labelpad=8)
ax.scatter(3,yy[0],s=35,color=purple,zorder=4,clip_on=False)
ax.annotate('2025 map · 3 seats\n0.06%\n229 of 410,400 draws',(3,yy[0]),(2.62,32),fontsize=12,linespacing=1.3,color=purple,arrowprops=dict(arrowstyle='-',color=purple,connectionstyle='angle,angleA=0,angleB=90,rad=0'))
ax.annotate('2023 map\n4 seats',(4,yy[1]),(4,13),ha='center',fontsize=12,color=charcoal,arrowprops=dict(arrowstyle='-',color=charcoal))
f.text(.092,.707,'Share of simulated plans',fontsize=13,fontweight='bold')
foot(f,'Source: North Carolina simulations · 410,400 saved draws across eight chains')
save(f,'03-north-carolina-seat-distribution')
