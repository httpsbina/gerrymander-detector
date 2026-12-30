from morning_readiness import *
import numpy as np
from matplotlib.patches import Rectangle
with (ROOT/'pilot-report.lock').open('a') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX)
 rows={(r['state'],r['tier']):r for r in csv.DictReader(open(ROOT/'status.csv'))}
 states=gp.read_file(BOUNDARY)
 assert digest(BOUNDARY)==json.loads((ROOT/'figures/linkedin-provenance.json').read_text())['public_boundaries'][2]['sha256']
 states=states[states.STUSPS.isin(SINGLE|{s for s,t in rows})].copy()
 day=datetime.now(ZoneInfo('America/New_York')).strftime('%B %d, %Y')
 md=build(day,states.sort_values('NAME'),rows)
 assert len(rows)==132 and len(states)==50
 complete={l.split('|')[2].strip() for l in md.splitlines() if '6/6' in l}
 snap=json.loads((ROOT/'rollout-dec06/county-controls/parallel-status.json').read_text())
 live={w['job'][0] for w in snap['workers']}
out=ROOT/'figures'/'state-progress'
out.mkdir(exist_ok=True)
names=['All six steps complete','Baseline frozen*','Awaiting confirmation','Baseline started','Queued for baseline','Single district']
colors=['#063943','#197A79','#FFC045','#89BDD5','#DFEAF1','#CBC9C5']
ink='#123143'
def cat(s):
 if s in SINGLE:return 5
 r=rows[s,'baseline']
 if s in complete:return 0
 if tier_label(r)=='Frozen':return 1
 if 'awaiting confirmation' in r['status']:return 2
 return 3 if r['steps'] else 4
seats=lambda s: 1 if s in SINGLE else int(rows[s,'baseline']['districts'])
states['k']=states.STUSPS.map(cat)
assert sum(map(seats,states.STUSPS))==435
stats=[(len(g),sum(map(seats,g.STUSPS))) for g in [states[states.k==k] for k in range(6)]]
print(stats,live)
for face in ('Arial.ttf','Arial Bold.ttf'):font_manager.fontManager.addfont('/System/Library/Fonts/Supplemental/'+face)
plt.rcParams.update({'font.family':'Arial','text.color':ink,'pdf.fonttype':42})
fig=plt.figure(figsize=(16,10),facecolor='white')
def txt(x,y,t,z=14,b=False,col=ink,ha='left'):
 fig.text(x,y,t,fontsize=z,weight='bold' if b else 'normal',color=col,ha=ha,va='center')
txt(.04,.945,'PEAK    /    CONGRESSIONAL REDISTRICTING',13,True,'#197A79')
txt(.96,.945,day,14,False,ink,'right')
frozen=sum(x for x,y in stats[:2]); left=sum(y for x,y in stats[2:5])
txt(.04,.878,f'{frozen} of 44 states have frozen their baseline simulations',30,True)
txt(.04,.82,f'{44-frozen} states covering {left} House seats still need a baseline freeze. All 44 passed both data checks.',17)
for part,bounds,crs in [(states[~states.STUSPS.isin(['HI','AK'])],[.022,.178,.666,.607],5070),(states[states.STUSPS=='AK'],[.026,.119,.119,.143],3338),(states[states.STUSPS=='HI'],[.154,.121,.083,.079],3759)]:
 ax=fig.add_axes(bounds);p=part.to_crs(crs)
 p.plot(ax=ax,color=[colors[k] for k in p.k],edgecolor='white',linewidth=1.25)
 ax.axis('off');ax.margins(.005)
 if crs==3759:
  from pyproj import Transformer
  trans=Transformer.from_crs(4326,3759,always_xy=True)
  x0,y0=trans.transform(-160.4,18.8);x1,y1=trans.transform(-154.6,22.45)
  ax.set_xlim(x0,x1);ax.set_ylim(y0,y1)
 for r in p.itertuples():
  s=r.STUSPS;g=r.geometry
  if g.geom_type=='MultiPolygon':g=max(g.geoms,key=lambda poly:poly.area)
  x,y=g.centroid.coords[0]
  dx,dy={'FL':(61000,-20000),'LA':(-52000,5000),'MI':(0,-14000),'TN':(-20000,0),'NC':(0,0),'ID':(0,-47000),'CA':(-21000,0),'KY':(28000,0),'VA':(55000,0),'MD':(0,0),'NY':(0,15000),'WV':(-15000,-15000)}.get(s,(0,0))
  leads={'VT':(-17,33),'NH':(-1,48),'MA':(35,15),'RI':(41,-2),'CT':(39,-19),'NJ':(36,-17),'DE':(41,-15),'MD':(45,-36)}
  if s=='HI':
   ax.text(.28,.05,'HI',transform=ax.transAxes,ha='center',weight='bold',size=13);continue
  if s in leads:
   ax.annotate(s,(x,y),leads[s],textcoords='offset points',ha='center',va='center',size=12,weight='bold',arrowprops=dict(arrowstyle='-',color='#486573',lw=.95),annotation_clip=False)
  else:ax.text(x+dx,y+dy,s,ha='center',va='center',weight='bold',fontsize=12 if s not in ('WV','ME') else 11,color='white' if r.k<2 else ink)
txt(.711,.728,'Baseline progress',16,True)
txt(.914,.728,'States',11,True,ink,'right');txt(.966,.728,'Seats',11,True,ink,'right')
for i,(n,m) in enumerate(stats):
 y=.666-i*.061
 fig.add_artist(Rectangle((.711,y-.011),.014,.022,transform=fig.transFigure,color=colors[i]))
 txt(.736,y,names[i],13)
 txt(.914,y,str(n),14,True,ink,'right');txt(.966,y,str(m),14,True,ink,'right')
txt(.711,.294,'Active workers',16,True);txt(.964,.294,datetime.fromisoformat(snap['time']).astimezone(ZoneInfo('America/New_York')).strftime('%I:%M %p ET'),11,False,ink,'right')
for j,s in enumerate(sorted(live)):
 g=[a['job'] for a in snap['workers'] if a['job'][0]==s];y=.248-.037*j
 txt(.711,y,states.loc[states.STUSPS==s,'NAME'].iloc[0],13,True)
 txt(.964,y,('Baseline' if g[0][1]=='baseline' else 'County splits')+'  ·  '+str(len(g))+' workers',13,False,ink,'right')
txt(.04,.081,'* Baseline frozen, with further work remaining on constraints or results. Single-district states are outside the study.',13)
txt(.04,.043,'Source: PEAK status.csv and scheduler records  ·  U.S. Census Bureau state boundaries  ·  National protocol only',12,False,'#456274')
for fmt in ('png','pdf'):fig.savefig(out/('US-progress.'+fmt),dpi=180)
fig.savefig(out/'preview.png',dpi=80)
with open(out/'states.csv','w') as f:
 w=csv.writer(f);w.writerow(['State','Code','Seats','Progress','Baseline','Compactness','County splits','Active workers'])
 for r in states.sort_values('NAME').itertuples():
  s=r.STUSPS;w.writerow([r.NAME,s,seats(s),names[r.k].rstrip('*'),*[rows[s,t]['status'] if s not in SINGLE else 'N/A' for t in ['baseline','compactness','counties']],sum(a['job'][0]==s for a in snap['workers'])])
