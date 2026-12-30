"""Materialize pilot production bundles using official block residents and audited assignments."""
import hashlib,json,shutil,sys,os
from pathlib import Path
from datetime import datetime,timezone
import geopandas as gpd,numpy as np,pandas as pd,shapely
ROOT=Path(__file__).resolve().parent;N=ROOT.parent;PROJECT=N.parent
sys.path.insert(0,str(N))
from gate_checks import inspect
from pilot_review import official,FIELDS
from protocol import digest
from pilot_votes import votes2024
D=PROJECT/'httpsbina/gerrymander-detector'
OLD=D/'outputs/analysis/rdh_rebuild_2026-11-02'
F={k:v for k,v in zip(FIELDS,['pres2020_D','pres2020_R','pres2024_D','pres2024_R'])}
refs={'TX':['PLANC2333','PLANC2193'],'NC':['C2025E','C2023E'],'RI':['RI2022'],'AL':['Livingston2023','Court2023'],'PA':['Carter']}
def edges(units):
 geom=units.geometry.array
 a,b=shapely.STRtree(geom).query(geom,predicate='intersects')
 take=a<b;a,b=a[take],b[take]; pairs=[]
 for i in range(0,len(a),300):
  x,y=a[i:i+300],b[i:i+300]
  common=shapely.intersection(shapely.boundary(geom[x]),shapely.boundary(geom[y]))
  keep=shapely.length(common)>0
  pairs.extend(zip(units.index[x[keep]],units.index[y[keep]]))
 return pd.DataFrame(pairs,columns=['left','right'])
def prepare(state):
 p=ROOT/state;cfg=json.loads((N/'states'/f'{state}.json').read_text())
 out=N/'pilot-data'/state;out.mkdir(parents=True,exist_ok=True)
 raw=N/'pilot-inputs'/state
 res=pd.read_csv(p/'residents.csv.gz',dtype={'block':str}).set_index('block',verify_integrity=True)
 res['county']=res.index.str[:5]
 geo=[];external=[]
 if state in ('AL','RI'):
  src=p/'unit_source.gpkg';u=gpd.read_file(src).set_index('unit_id')
  mp=p/'block_units.csv.gz';m=pd.read_csv(mp,dtype=str).set_index('block').unit_id
  geo=[src,mp]
 elif state=='PA':
  base=PROJECT/'pennsylvania-pilot-20261201/validated-topology'
  evidence=json.loads((base/'report.json').read_text())
  assert all(digest(base/n)==sha for n,sha in evidence['output_sha256'].items())
  u=gpd.read_file(base/'units.gpkg').rename(columns={'UNIQUE_ID':'unit_id','CONG_DIST':'Carter','TOTPOP':'population'}).set_index('unit_id')
  u['county']='42'+u.county.astype(str).str.zfill(3)
  m=pd.read_csv(base/'block_to_unit.csv',dtype=str).set_index('GEOID20').UNIQUE_ID
  from pa_merge import coarsen
  u,m,pa_edges=coarsen(u,m,base,p,cfg)
  geo=[base/n for n in [*evidence['output_sha256'],'report.json']]+[p/'whole-block-coarsening.json']
 elif state=='TX':
  base=PROJECT/'redraw-comparison-20261124'
  src=base/'refined_candidate/refined_tx_parts.gpkg';mp=base/'block_parts/block_part_assignments.csv'
  assert digest(src)==json.loads((src.parent/'provenance.json').read_text())['candidate_sha256']
  u=gpd.read_file(src).rename(columns={'UNIQUE_ID':'unit_id','CONG_DIST':'PLANC2333','CONG_DIST_2021':'PLANC2193','TOTPOP':'population','COUNTY_FIPS':'county'}).set_index('unit_id')
  m=pd.read_csv(mp,dtype={'GEOID20':str}).set_index('GEOID20').polygon_part.map(lambda n:f'part-{n:05d}')
  geo=[src,mp,src.parent/'provenance.json',mp.parent/'provenance.json',base/'inputs/planc2193_blk.zip']
 else:
  base=OLD/'nc_block_union_candidate';src=base/'nc_block_union_candidate.gpkg';mp=OLD/'nc_block_audit/blocks_master.csv'
  u=gpd.read_file(src).rename(columns={'UNIQUE_ID':'unit_id','DISTRICT_2025':'C2025E','DISTRICT_2023':'C2023E','TOTPOP':'population'}).set_index('unit_id')
  bm=pd.read_csv(mp,dtype={'GEOID20':str}).set_index('GEOID20')
  key=bm.PRECINCTID.replace({'WAKE-:-01-07 & WAKE-:-01-07A':'WAKE-:-01-07'})+'|'+bm.DISTRICT_2023.astype(str).str.zfill(2)
  split=bm.groupby(key).DISTRICT_2025.transform('nunique')>1
  m=key.copy();m.loc[split]+='|25-'+bm.loc[split,'DISTRICT_2025'].astype(str).str.zfill(2)
  geo=[src,mp,base/'candidate_audit.json']
 res['unit_id']=m.reindex(res.index)
 if res.unit_id.isna().any():raise ValueError(f'{res.unit_id.isna().sum()} missing real block assignments')
 by=res.groupby('unit_id')
 if not by.county.nunique().eq(1).all():raise ValueError(f'{sum(by.county.nunique()>1)} units span counties')
 if set(by.groups)!=set(u.index):raise ValueError(f'{len(set(u.index)-set(by.groups))} units without matched Census blocks')
 u['county']=by.county.first()
 delta=by.population.sum()-u.population
 if delta.ne(0).any():raise ValueError(f'{delta.ne(0).sum()} unit populations differ (absolute total {delta.abs().sum()})')
 u=u[['population','county',*refs[state],'geometry']].sort_index()
 u.reset_index().to_file(out/'units.gpkg',layer='units')
 pts=gpd.GeoDataFrame(res[['population','unit_id']],geometry=gpd.points_from_xy(res.lon,res.lat),crs=4269)
 pts.rename_axis('point_id').reset_index().to_file(out/'points.gpkg',layer='points')
 if state=='PA':
  e=pa_edges
  x=cfg['manual_edges'][0];mask=e.apply(lambda r:set(r)=={x['left'],x['right']},axis=1)
  assert mask.sum()==1;e=e[~mask]
 else:e=edges(u)
 e.to_csv(out/'rook.csv',index=False)
 b=pd.read_csv(raw/'block_votes.csv.gz',dtype={'GEOID20':str},float_precision='round_trip').set_index('GEOID20')
 assert set(b.index)==set(res.index)
 if state=='NC':
  from county_only import documented
  b['county']=b.index.str[:5]
  b[FIELDS]=documented(b,p)
 blocks=res[['unit_id','county','population']].join(b[FIELDS].rename(columns=F))
 blocks.to_csv(out/'block_votes.csv.gz',index_label='block')
 res[['population']].to_csv(out/'resident_blocks.csv.gz')
 shutil.copyfile(p/'census.csv',out/'census.csv')
 ctl=pd.read_csv(p/'county_canvass.csv',dtype={'county':str}).set_index('county') if state=='NC' else official(state)
 ctl.rename(columns=F).to_csv(out/'county_returns.csv')
 rv=json.loads((raw/'vote_gate.json').read_text())
 assert digest(raw/'block_votes.csv.gz')==rv['block_votes_sha256']
 archive=next(p.glob('*2020.pl.zip'))
 pins={f.name:json.loads(f.read_text()) for f in p.glob('*.receipt.json')}
 source_manifest=json.loads((N/'control-transcriptions/source-manifest.json').read_text())
 def existed(path,url):
  return dict(file=str(path),url=url,sha256=digest(path),local_file_timestamp=datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat(),verified=datetime.now(timezone.utc).isoformat())
 receipts=[]
 for path in [N/'pilot-inputs'/f'{state.lower()}_2020_gen_2020_blocks.zip',votes2024(state)]:
  year='2020' if '_2020_gen' in path.name else '2024'
  full={'AL':'alabama','TX':'texas','NC':'north-carolina','PA':'pennsylvania','RI':'rhode-island'}[state]
  rfile=path.with_name(path.name+'.receipt.json')
  receipts.append(json.loads(rfile.read_text()) if rfile.exists() else existed(path,f'https://redistrictingdatahub.org/state/{full}/'))
 for name,r in [('federalelections2020.xlsx','https://www.fec.gov/documents/4228/federalelections2020.xlsx'),('2024presgeresults.xlsx','https://www.fec.gov/documents/5645/2024presgeresults.xlsx')]:
  receipts.append(existed(N/'pilot-inputs'/name,r))
 if state in ('AL','RI','PA'):
  prev=json.loads((raw/'county_review.json').read_text())['source']['input_sha256']
  for n,sha in prev.items():
   if n in source_manifest:
    assert sha==source_manifest[n]['sha256']
    receipts.append(existed(N/'pilot-inputs/controls'/n,source_manifest[n]['url']))
 if state in ('NC','TX'):
  for receipt in (D/'data/external/rdh/rebuild_2026-11-02'/('texas' if state=='TX' else 'north_carolina')).glob('*.receipt.json'):
   receipts.append(json.loads(receipt.read_text()))
 if state=='PA':
  source=json.loads((PROJECT/'pennsylvania-pilot-20261201/sources.json').read_text())['sources']
  for n,url in source.items():
   path=PROJECT/'pennsylvania-pilot-20261201/inputs'/n
   if path.is_file():receipts.append(existed(path,url))
 plan_url={'AL':pins['current.geojson.receipt.json']['url'] if state=='AL' else '', 'RI':json.loads((ROOT/'cd119.zip.receipt.json').read_text())['url'],'PA':'https://www.pacourts.us/Storage/media/pdfs/20220125/223018-carterplanblockequivalencyfile.xlsx','NC':'https://redistrictingdatahub.org/state/north-carolina/','TX':'https://data.capitol.texas.gov/dataset/planc2193'}[state]
 geo_manifest={str(f):digest(f) for f in geo}
 (out/'evidence.json').write_text(json.dumps(dict(sources=pins,source_inputs=receipts,cd119=json.loads((ROOT/'cd119.zip.receipt.json').read_text()),derived_geography=geo_manifest,source_raw_votes=rv['inputs']),indent=2))
 url=pins[archive.name+'.receipt.json']['url']
 src={k:dict(url=url,file='census.csv',dataset='2020_PL94_171_P1_total') for k in ['census']}
 src.update(resident_blocks=dict(file='resident_blocks.csv.gz',url=url),block_votes=dict(file='block_votes.csv.gz',url=receipts[0].get('url',receipts[0].get('source_page'))))
 for k in ['pres2024','pres2020']:src[k]=dict(file='evidence.json',url='https://www.fec.gov/introduction-campaign-finance/election-and-voting-information/')
 for k in ['plan_history','topology']:src[k]=dict(file='evidence.json',url=plan_url)
 if len(ctl.columns):
  cu={'AL':'https://www.sos.alabama.gov/alabama-votes/voter/election-information','NC':pins['county2020.pdf.receipt.json']['url'] if state=='NC' else '', 'RI':'https://www.ri.gov/election/results/2024/general_election/data/','PA':'https://www.pa.gov/agencies/dos/resources/voting-and-elections-resources/voting-and-election-statistics/election-data'}[state]
  src['county_returns']=dict(file='county_returns.csv',url=cu)
 contract=dict(state=state,reference_plans_current_first=refs[state],mid_decade_redraw=len(refs[state])>1,verified_manual_edges=cfg['manual_edges'],population_basis='PL94_171_2020',pl94_resident_total=int(res.population.sum()),congressional_population_total=int(res.population.sum()),certified_votes={F[k]:v['certified'] for k,v in rv['totals'].items()},sources=src,files={f.name:digest(f) for f in out.iterdir() if f.is_file() and f.name!='controls.json'})
 (out/'controls.json').write_text(json.dumps(contract,indent=2))
 report=inspect(cfg,out);(p/'gate.json').write_text(json.dumps(report,indent=2))
 print(state,len(u),len(e),{k:v for k,v in report.items() if v['status']!='pass'},flush=True)
if __name__=='__main__':
 for state in sys.argv[1:]:
  try:prepare(state)
  except Exception:
   import traceback;traceback.print_exc()
